from __future__ import annotations

import operator
import re
from collections import defaultdict, deque
from typing import Annotated, Any, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from app.agents.code_reviewer import CodeReviewer
from app.agents.project_analyzer import ProjectAnalyzer
from app.harness.runtime import HarnessRuntime
from app.persistence.db import Database, from_json, get_db, new_id, to_json, utc_now_iso
from app.providers.llm import LLMProvider


def _merge_dicts(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    merged = dict(left or {})
    merged.update(right or {})
    return merged


class CompiledWorkflowState(TypedDict, total=False):
    task_id: str
    workflow_id: str
    actor: str
    repo_path: str
    inputs: dict[str, Any]
    node_outputs: Annotated[dict[str, Any], _merge_dicts]
    node_statuses: Annotated[dict[str, str], _merge_dicts]
    node_io_traces: Annotated[dict[str, Any], _merge_dicts]
    executed_order: Annotated[list[str], operator.add]
    paused_node: str | None
    approved_nodes: list[str]
    final_output: Annotated[dict[str, Any], _merge_dicts]


TEMPLATE_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}")


def resolve_mapping_value(expr: Any, state: dict[str, Any]) -> Any:
    """Resolve `{{inputs.key}}` or `{{node_id.field.nested}}` placeholders safely."""
    if not isinstance(expr, str):
        return expr

    def lookup(path: str) -> Any:
        parts = path.split(".")
        if parts[0] == "inputs":
            cur: Any = state.get("inputs", {})
            parts = parts[1:]
        else:
            cur = state.get("node_outputs", {})
        for p in parts:
            if isinstance(cur, dict) and p in cur:
                cur = cur[p]
            else:
                return ""
        return cur

    stripped = expr.strip()
    full_m = TEMPLATE_RE.fullmatch(stripped)
    if full_m:
        return lookup(full_m.group(1))

    def repl(m: re.Match[str]) -> str:
        val = lookup(m.group(1))
        return str(val)

    return TEMPLATE_RE.sub(repl, expr)


def evaluate_condition(expr: str | None, state: dict[str, Any]) -> bool:
    """Safe, eval-free condition evaluator supporting `and`/`or`, comparisons, and `default`/`else`."""
    if not expr or not expr.strip() or expr.strip().lower() in {"default", "else", "true", "always"}:
        return True
    stripped = expr.strip()
    if stripped.lower() == "false":
        return False

    if " or " in stripped:
        return any(evaluate_condition(part, state) for part in stripped.split(" or "))
    if " and " in stripped:
        return all(evaluate_condition(part, state) for part in stripped.split(" and "))

    for op in ("==", "!=", ">=", "<=", ">", "<", " contains ", " in "):
        if op in stripped:
            lhs_raw, rhs_raw = stripped.split(op, 1)
            lhs = resolve_mapping_value(lhs_raw.strip(), state)
            rhs_str = rhs_raw.strip().strip("'\"")
            rhs: Any = rhs_str
            if rhs_str.lower() == "true":
                rhs = True
            elif rhs_str.lower() == "false":
                rhs = False
            else:
                try:
                    rhs = float(rhs_str) if "." in rhs_str else int(rhs_str)
                except ValueError:
                    pass
            try:
                if op == "==":
                    return str(lhs).lower() == str(rhs).lower()
                if op == "!=":
                    return str(lhs).lower() != str(rhs).lower()
                if op == ">=":
                    return float(lhs) >= float(rhs)
                if op == "<=":
                    return float(lhs) <= float(rhs)
                if op == ">":
                    return float(lhs) > float(rhs)
                if op == "<":
                    return float(lhs) < float(rhs)
                if op == " contains ":
                    return str(rhs) in str(lhs)
                if op == " in ":
                    return str(lhs) in str(rhs)
            except (TypeError, ValueError):
                return False

    val = resolve_mapping_value(stripped, state)
    return bool(val)


def compute_taken_edges(definition: dict[str, Any], node_statuses: dict[str, str], state: dict[str, Any]) -> list[str]:
    """Infer traversed edge IDs from completed/waiting node statuses and conditional edge evaluation."""
    edges = definition.get("edges") or []
    outgoing: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in edges:
        outgoing[e["source"]].append(e)

    taken: list[str] = []
    for src, out_edges in outgoing.items():
        if src not in node_statuses:
            continue
        has_cond = any(bool(e.get("condition")) for e in out_edges)
        if has_cond:
            non_default = [
                e for e in out_edges if (e.get("condition") or "").strip().lower() not in {"", "default", "else"}
            ]
            default_edges = [
                e for e in out_edges if (e.get("condition") or "").strip().lower() in {"", "default", "else"}
            ]
            matched_edge = None
            for e in non_default:
                if evaluate_condition(e.get("condition"), state) and e["target"] in node_statuses:
                    matched_edge = e
                    break
            if matched_edge is None:
                for e in default_edges:
                    if e["target"] in node_statuses:
                        matched_edge = e
                        break
            if matched_edge is not None:
                taken.append(matched_edge["id"])
        else:
            for e in out_edges:
                if e["target"] in node_statuses:
                    taken.append(e["id"])
    return taken


DEFAULT_WORKFLOW_TEMPLATES: list[dict[str, Any]] = [
    {
        "name": "PR 变更风险与规范治理流水线",
        "description": "并行执行代码审查与知识检索，经条件判断高风险后触发人工审批，再生成综合治理结论。",
        "definition": {
            "nodes": [
                {"id": "start", "type": "start", "label": "开始", "position": {"x": 60, "y": 180}, "config": {}},
                {
                    "id": "review_pr",
                    "type": "agent",
                    "label": "PR 风险审查 Agent",
                    "position": {"x": 280, "y": 90},
                    "config": {"agent_type": "reviewer"},
                    "input_mapping": {"diff_text": "{{inputs.diff_text}}"},
                },
                {
                    "id": "rag_norms",
                    "type": "rag_query",
                    "label": "检索团队规范 (RAG)",
                    "position": {"x": 280, "y": 270},
                    "config": {"collection": "default", "query": "PR review security standards", "top_k": 3},
                },
                {
                    "id": "risk_gate",
                    "type": "condition",
                    "label": "风险阈值分流",
                    "position": {"x": 540, "y": 180},
                    "config": {"expression": "{{review_pr.risk_score}} >= 0.4"},
                },
                {
                    "id": "human_signoff",
                    "type": "human_approval",
                    "label": "高风险人工审核",
                    "position": {"x": 790, "y": 90},
                    "config": {"reason": "PR 风险分达到阈值，需 Tech Lead 审核放行"},
                },
                {
                    "id": "end",
                    "type": "end",
                    "label": "归档输出",
                    "position": {"x": 1030, "y": 180},
                    "config": {},
                },
            ],
            "edges": [
                {"id": "e1", "source": "start", "target": "review_pr", "label": "并行分支 A"},
                {"id": "e2", "source": "start", "target": "rag_norms", "label": "并行分支 B"},
                {"id": "e3", "source": "review_pr", "target": "risk_gate", "label": "汇聚"},
                {"id": "e4", "source": "rag_norms", "target": "risk_gate", "label": "汇聚"},
                {"id": "e5", "source": "risk_gate", "target": "human_signoff", "condition": "{{review_pr.risk_score}} >= 0.4", "label": "高风险"},
                {"id": "e6", "source": "risk_gate", "target": "end", "condition": "{{review_pr.risk_score}} < 0.4", "label": "低风险直通"},
                {"id": "e7", "source": "human_signoff", "target": "end", "label": "审批通过"},
            ],
        },
    },
    {
        "name": "架构扫描 + Skill 治理工作流",
        "description": "先扫描项目依赖结构，再把模块输出映射到治理 Skill（以 workflow_runner 身份校验审批）并输出报告。",
        "definition": {
            "nodes": [
                {"id": "start", "type": "start", "label": "开始", "position": {"x": 80, "y": 160}, "config": {}},
                {
                    "id": "scan_repo",
                    "type": "agent",
                    "label": "项目架构分析",
                    "position": {"x": 320, "y": 160},
                    "config": {"agent_type": "analyzer"},
                },
                {
                    "id": "end",
                    "type": "end",
                    "label": "完成",
                    "position": {"x": 620, "y": 160},
                    "config": {},
                },
            ],
            "edges": [
                {"id": "e1", "source": "start", "target": "scan_repo", "label": "扫描"},
                {"id": "e2", "source": "scan_repo", "target": "end", "label": "输出"},
            ],
        },
    },
    {
        "name": "并行扇出 + I/O 映射 + 复合条件分支模板",
        "description": "通过 Parallel 节点同时触发架构扫描与知识检索，将 summary.risk_score 重映射为 risk_num 后进入复合条件与 else 兜底分支。",
        "definition": {
            "nodes": [
                {"id": "start", "type": "start", "label": "开始", "position": {"x": 48, "y": 180}, "config": {}},
                {"id": "fanout", "type": "parallel", "label": "并行扇出", "position": {"x": 260, "y": 180}, "config": {}},
                {
                    "id": "arch_scan",
                    "type": "agent",
                    "label": "架构扫描",
                    "position": {"x": 490, "y": 80},
                    "config": {"agent_type": "analyzer"},
                    "output_mapping": {"risk_num": "summary.risk_score"},
                },
                {
                    "id": "policy_rag",
                    "type": "rag_query",
                    "label": "规范检索",
                    "position": {"x": 490, "y": 280},
                    "config": {"collection": "default", "query": "{{inputs.query}}", "top_k": 3},
                },
                {
                    "id": "route_risk",
                    "type": "condition",
                    "label": "复合风险路由",
                    "position": {"x": 740, "y": 180},
                    "config": {"expression": "{{arch_scan.risk_num}} >= 0.35"},
                },
                {
                    "id": "approval_branch",
                    "type": "human_approval",
                    "label": "高耦合人工审批",
                    "position": {"x": 980, "y": 80},
                    "config": {"reason": "架构风险分 >= 0.35，需要架构师审核"},
                },
                {"id": "end", "type": "end", "label": "归档完成", "position": {"x": 1200, "y": 180}, "config": {}},
            ],
            "edges": [
                {"id": "p1", "source": "start", "target": "fanout", "label": "启动"},
                {"id": "p2", "source": "fanout", "target": "arch_scan", "label": "并行 A"},
                {"id": "p3", "source": "fanout", "target": "policy_rag", "label": "并行 B"},
                {"id": "p4", "source": "arch_scan", "target": "route_risk", "label": "汇聚"},
                {"id": "p5", "source": "policy_rag", "target": "route_risk", "label": "汇聚"},
                {"id": "p6", "source": "route_risk", "target": "approval_branch", "condition": "{{arch_scan.risk_num}} >= 0.35", "label": "高风险分支"},
                {"id": "p7", "source": "route_risk", "target": "end", "condition": "else", "label": "低风险兜底 (else)"},
                {"id": "p8", "source": "approval_branch", "target": "end", "label": "审批放行"},
            ],
        },
    },
]


class WorkflowCompilerService:
    """
    Validates, persists, and compiles visual Workflow JSON into an executable LangGraph StateGraph.
    Supports:
    - DAG & node contract validation
    - Input/output field mapping (`{{node_id.field}}`)
    - Conditional branches
    - Parallel fan-out & fan-in via LangGraph reducers
    - Skill execution with strict `agent_code="workflow_runner"` approval enforcement
    - Node-level human approval pause & resume via HarnessRuntime
    """

    def __init__(
        self,
        db: Database | None = None,
        harness: HarnessRuntime | None = None,
        llm_provider: LLMProvider | None = None,
        rag_service: Any | None = None,
        skill_registry: Any | None = None,
        mcp_service: Any | None = None,
    ) -> None:
        self.db = db or get_db()
        self.harness = harness or HarnessRuntime(self.db)
        self.llm = llm_provider or LLMProvider(self.db)
        self.rag = rag_service
        self.skills = skill_registry
        self.mcp = mcp_service
        self.analyzer = ProjectAnalyzer(self.llm)
        self.reviewer = CodeReviewer(self.llm)
        self._seed_default_workflows()

    def attach_services(self, rag_service: Any = None, skill_registry: Any = None, mcp_service: Any = None) -> None:
        if rag_service is not None:
            self.rag = rag_service
        if skill_registry is not None:
            self.skills = skill_registry
        if mcp_service is not None:
            self.mcp = mcp_service

    def _seed_default_workflows(self) -> None:
        existing_names = {
            r["name"] for r in self.db.fetchall("SELECT name FROM workflows")
        }
        for tpl in DEFAULT_WORKFLOW_TEMPLATES:
            if tpl["name"] not in existing_names:
                self.create_workflow(tpl["name"], tpl["description"], tpl["definition"])

    # ---------- CRUD ----------
    def create_workflow(self, name: str, description: str, definition: dict[str, Any]) -> dict[str, Any]:
        validation = self.validate_definition(definition)
        wid = new_id("wfl")
        now = utc_now_iso()
        self.db.execute(
            """
            INSERT INTO workflows (id, name, description, version, definition_json, validation_json, created_at, updated_at)
            VALUES (?, ?, ?, 1, ?, ?, ?, ?)
            """,
            (wid, name, description, to_json(definition), to_json(validation), now, now),
        )
        return self.get_workflow(wid) or {}

    def update_workflow(self, workflow_id: str, name: str, description: str, definition: dict[str, Any]) -> dict[str, Any]:
        existing = self.get_workflow(workflow_id)
        if not existing:
            raise ValueError(f"Workflow '{workflow_id}' not found")
        validation = self.validate_definition(definition)
        now = utc_now_iso()
        self.db.execute(
            """
            UPDATE workflows
            SET name = ?, description = ?, version = version + 1,
                definition_json = ?, validation_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (name, description, to_json(definition), to_json(validation), now, workflow_id),
        )
        return self.get_workflow(workflow_id) or {}

    def get_workflow(self, workflow_id: str) -> dict[str, Any] | None:
        row = self.db.fetchone("SELECT * FROM workflows WHERE id = ?", (workflow_id,))
        if not row:
            return None
        return {
            "id": row["id"],
            "name": row["name"],
            "description": row["description"],
            "version": int(row["version"]),
            "definition": from_json(row["definition_json"], {}),
            "validation": from_json(row["validation_json"], {}),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_workflows(self) -> list[dict[str, Any]]:
        rows = self.db.fetchall("SELECT * FROM workflows ORDER BY updated_at DESC")
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "description": r["description"],
                "version": int(r["version"]),
                "definition": from_json(r["definition_json"], {}),
                "validation": from_json(r["validation_json"], {}),
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def delete_workflow(self, workflow_id: str) -> bool:
        return self.db.execute("DELETE FROM workflows WHERE id = ?", (workflow_id,)) > 0

    # ---------- Validation ----------
    def validate_definition(self, definition: dict[str, Any]) -> dict[str, Any]:
        errors: list[str] = []
        warnings: list[str] = []
        nodes = definition.get("nodes") or []
        edges = definition.get("edges") or []

        if not nodes:
            errors.append("Workflow must contain at least one node.")
            return {"valid": False, "errors": errors, "warnings": warnings, "topological_order": []}

        node_map: dict[str, dict[str, Any]] = {}
        start_nodes: list[str] = []
        end_nodes: list[str] = []
        for n in nodes:
            nid = n.get("id")
            if not nid:
                errors.append("Found node without an 'id'.")
                continue
            if nid in node_map:
                errors.append(f"Duplicate node id '{nid}'.")
            node_map[nid] = n
            ntype = n.get("type")
            if ntype == "start":
                start_nodes.append(nid)
            if ntype == "end":
                end_nodes.append(nid)
            cfg = n.get("config") or {}
            if ntype == "skill" and not cfg.get("skill_code"):
                errors.append(f"Skill node '{nid}' is missing config.skill_code.")
            if ntype == "mcp_tool" and (not cfg.get("server_id") or not cfg.get("tool_name")):
                errors.append(f"MCP node '{nid}' requires config.server_id and config.tool_name.")

        if len(start_nodes) != 1:
            errors.append(f"Workflow must have exactly one 'start' node (found {len(start_nodes)}).")
        if not end_nodes:
            warnings.append("Workflow has no explicit 'end' node; terminal nodes will end automatically.")

        # Graph connectivity & DAG check
        adj: dict[str, list[str]] = defaultdict(list)
        indeg: dict[str, int] = {nid: 0 for nid in node_map}
        for e in edges:
            src, tgt = e.get("source"), e.get("target")
            if src not in node_map:
                errors.append(f"Edge '{e.get('id')}' references unknown source node '{src}'.")
                continue
            if tgt not in node_map:
                errors.append(f"Edge '{e.get('id')}' references unknown target node '{tgt}'.")
                continue
            adj[src].append(tgt)
            indeg[tgt] = indeg.get(tgt, 0) + 1

        q = deque([nid for nid, d in indeg.items() if d == 0])
        topo: list[str] = []
        while q:
            cur = q.popleft()
            topo.append(cur)
            for nxt in adj[cur]:
                indeg[nxt] -= 1
                if indeg[nxt] == 0:
                    q.append(nxt)

        if len(topo) != len(node_map):
            errors.append("Workflow graph contains a cycle; LangGraph workflow definitions must be acyclic DAGs.")

        layers: list[list[str]] = []
        if len(topo) == len(node_map):
            layer_idx: dict[str, int] = {}
            for nid in topo:
                preds = [e["source"] for e in edges if e.get("target") == nid and e.get("source") in layer_idx]
                lv = max((layer_idx[p] for p in preds), default=-1) + 1
                layer_idx[nid] = lv
            max_lv = max(layer_idx.values(), default=0)
            layers = [[nid for nid in topo if layer_idx[nid] == lv] for lv in range(max_lv + 1)]

        outgoing_edges: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for e in edges:
            if e.get("source") in node_map and e.get("target") in node_map:
                outgoing_edges[e["source"]].append(e)

        parallel_groups: list[dict[str, Any]] = []
        conditional_routers: list[dict[str, Any]] = []
        for nid, out_list in outgoing_edges.items():
            has_cond = any(bool(e.get("condition")) for e in out_list)
            if has_cond or node_map[nid].get("type") == "condition":
                conditional_routers.append(
                    {
                        "node_id": nid,
                        "branches": [
                            {"edge_id": e.get("id"), "target": e["target"], "condition": e.get("condition") or "default"}
                            for e in out_list
                        ],
                    }
                )
            elif len(out_list) > 1 or node_map[nid].get("type") == "parallel":
                parallel_groups.append({"source": nid, "targets": [e["target"] for e in out_list]})

        template_warnings: list[str] = []
        known_roots = set(node_map.keys()) | {"inputs"}
        for n in nodes:
            for mkey, expr in (n.get("input_mapping") or {}).items():
                if isinstance(expr, str):
                    for ref in TEMPLATE_RE.findall(expr):
                        root_ref = ref.split(".")[0]
                        if root_ref not in known_roots:
                            template_warnings.append(
                                f"Node '{n['id']}' input_mapping.{mkey} references unknown node '{root_ref}'."
                            )
            cfg_q = (n.get("config") or {}).get("query")
            if isinstance(cfg_q, str):
                for ref in TEMPLATE_RE.findall(cfg_q):
                    root_ref = ref.split(".")[0]
                    if root_ref not in known_roots:
                        template_warnings.append(f"Node '{n['id']}' config.query references unknown node '{root_ref}'.")
        for e in edges:
            cond = e.get("condition") or ""
            for ref in TEMPLATE_RE.findall(cond):
                root_ref = ref.split(".")[0]
                if root_ref not in known_roots:
                    template_warnings.append(f"Edge '{e.get('id')}' condition references unknown node '{root_ref}'.")
        warnings.extend(template_warnings)

        return {
            "valid": len(errors) == 0,
            "errors": errors,
            "warnings": warnings,
            "node_count": len(node_map),
            "edge_count": len(edges),
            "topological_order": topo,
            "compile_preview": {
                "topological_layers": layers,
                "parallel_groups": parallel_groups,
                "conditional_routers": conditional_routers,
                "template_warnings": template_warnings,
            },
        }

    # ---------- Compilation to LangGraph StateGraph ----------
    def compile_to_langgraph(
        self, definition: dict[str, Any], start_node_override: str | list[str] | None = None,
        *, approved_nodes: tuple[str, ...] = (),
    ):
        validation = self.validate_definition(definition)
        if not validation["valid"]:
            raise ValueError(f"Invalid workflow definition: {'; '.join(validation['errors'])}")

        nodes = definition["nodes"]
        edges = definition.get("edges") or []
        node_map = {n["id"]: n for n in nodes}
        outgoing: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for e in edges:
            outgoing[e["source"]].append(e)

        start_ids = start_node_override or next(n["id"] for n in nodes if n["type"] == "start")

        builder = StateGraph(CompiledWorkflowState)
        for n in nodes:
            builder.add_node(n["id"], self._make_node_callable(n, outgoing.get(n["id"], [])))

        for start_id in ([start_ids] if isinstance(start_ids, str) else start_ids):
            builder.add_edge(START, start_id)

        for nid, n in node_map.items():
            out_edges = outgoing.get(nid, [])
            if n["type"] == "end" or not out_edges:
                builder.add_edge(nid, END)
                continue

            has_conditions = n["type"] != "human_approval" and any(bool(e.get("condition")) for e in out_edges)
            if has_conditions:

                def make_cond_router(edge_list: list[dict[str, Any]]):
                    non_default = [
                        e
                        for e in edge_list
                        if (e.get("condition") or "").strip().lower() not in {"", "default", "else"}
                    ]
                    default_edges = [
                        e
                        for e in edge_list
                        if (e.get("condition") or "").strip().lower() in {"", "default", "else"}
                    ]

                    def router(state: CompiledWorkflowState) -> str:
                        for edge in non_default:
                            if evaluate_condition(edge.get("condition"), dict(state)):
                                return edge["target"]
                        if default_edges:
                            return default_edges[0]["target"]
                        return edge_list[-1]["target"]

                    return router

                path_map = {e["target"]: e["target"] for e in out_edges}
                builder.add_conditional_edges(nid, make_cond_router(out_edges), path_map)
            else:
                # Fan-out (1 or multiple parallel downstream nodes!)
                for e in out_edges:
                    builder.add_edge(nid, e["target"])

        # Stop before the *whole* parallel step. A node-local snapshot cannot
        # see sibling results or know which of their successors remain to run.
        gates = [n["id"] for n in nodes if n["type"] == "human_approval" and n["id"] not in approved_nodes]
        if gates:
            return builder.compile(checkpointer=MemorySaver(), interrupt_before=gates)
        return builder.compile()

    def _make_node_callable(self, node: dict[str, Any], out_edges: list[dict[str, Any]]):
        nid = node["id"]
        ntype = node["type"]
        cfg = node.get("config") or {}
        in_map = node.get("input_mapping") or {}
        out_map = node.get("output_mapping") or {}

        def _exec(state: CompiledWorkflowState) -> CompiledWorkflowState:
            tid = state["task_id"]

            self.harness.events.append(tid, "node_entered", node_name=nid, payload={"type": ntype, "label": node.get("label", nid)})

            # Resolve mapped inputs
            resolved_inputs: dict[str, Any] = {}
            for k, expr in in_map.items():
                resolved_inputs[k] = resolve_mapping_value(expr, dict(state))

            output: dict[str, Any] = {}
            if ntype == "start":
                output = {"started": True, **dict(state.get("inputs") or {})}

            elif ntype == "parallel":
                output = {"fan_out": [e["target"] for e in out_edges], **resolved_inputs}

            elif ntype == "condition":
                expr = cfg.get("expression", "true")
                matched = evaluate_condition(expr, dict(state))
                output = {"expression": expr, "matched": matched}

            elif ntype == "agent":
                raw_agent_type = str(cfg.get("agent_type", "analyzer")).strip().lower()
                agent_aliases = {
                    "pr_reviewer": "reviewer",
                    "code_reviewer": "reviewer",
                    "project_analyzer": "analyzer",
                    "architect": "analyzer",
                    "learning_coach": "coach",
                    "security_reviewer": "reviewer",
                }
                agent_type = agent_aliases.get(raw_agent_type, raw_agent_type)
                repo_path = resolved_inputs.get("repo_path") or cfg.get("repo_path") or state.get("repo_path", ".")
                if agent_type == "reviewer":
                    diff = resolved_inputs.get("diff_text") or cfg.get("diff_text") or state.get("inputs", {}).get("diff_text", "")
                    output = self.reviewer.review(repo_path=repo_path, diff_text=str(diff), task_id=tid)
                elif agent_type == "analyzer":
                    output = self.analyzer.analyze(repo_path=repo_path, task_id=tid)
                else:
                    prompt_text = resolve_mapping_value(cfg.get("prompt", "Summarize inputs"), dict(state))
                    llm_res = self.llm.complete(agent_type, f"{prompt_text}\nInputs: {resolved_inputs}", task_id=tid)
                    output = {"content": llm_res["content"], "trace_id": llm_res["trace_id"]}

            elif ntype == "rag_query":
                if self.rag is None:
                    output = {"results": [], "warning": "RAG service not attached"}
                else:
                    col = cfg.get("collection", "default")
                    q = str(resolve_mapping_value(cfg.get("query", ""), dict(state)) or resolved_inputs.get("query", ""))
                    top_k = int(cfg.get("top_k", 4))
                    output = self.rag.search(collection=col, query=q, top_k=top_k, actor=state.get("actor", "*"))

            elif ntype == "skill":
                if self.skills is None:
                    raise RuntimeError("SkillRegistry not attached to WorkflowCompilerService")
                skill_code = cfg["skill_code"]
                skill_inputs = {**cfg.get("static_inputs", {}), **resolved_inputs}
                # STRICT APPROVAL IDENTITY: visual workflows ALWAYS run as `workflow_runner`
                output = self.skills.invoke_skill(
                    skill_code=skill_code,
                    agent_code="workflow_runner",
                    inputs=skill_inputs,
                    task_id=tid,
                )

            elif ntype == "mcp_tool":
                if self.mcp is None:
                    raise RuntimeError("McpService not attached to WorkflowCompilerService")
                tool_args = {**cfg.get("arguments", {}), **resolved_inputs}
                output = self.mcp.invoke_tool(
                    server_id_or_name=cfg["server_id"],
                    tool_name=cfg["tool_name"],
                    arguments=tool_args,
                    agent_code="workflow_runner",
                )

            elif ntype == "human_approval":
                if nid not in state["approved_nodes"] or nid in state["node_outputs"]:
                    raise ValueError(f"Missing or already consumed approval for '{nid}'")
                output = {"approved": True, "node_id": nid}

            elif ntype == "end":
                output = {"completed": True, "summary_keys": sorted((state.get("node_outputs") or {}).keys())}

            # Optional output mapping remapping (supports dot paths e.g. summary.risk_score)
            raw_output = dict(output) if isinstance(output, dict) else output
            if out_map and isinstance(output, dict):
                remapped = dict(output)
                for dest_key, src_expr in out_map.items():
                    if src_expr in output:
                        remapped[dest_key] = output[src_expr]
                    elif "." in str(src_expr):
                        cur: Any = output
                        for part in str(src_expr).split("."):
                            if isinstance(cur, dict) and part in cur:
                                cur = cur[part]
                            else:
                                cur = None
                                break
                        if cur is not None:
                            remapped[dest_key] = cur
                    elif TEMPLATE_RE.search(str(src_expr)):
                        remapped[dest_key] = resolve_mapping_value(src_expr, dict(state))
                output = remapped

            io_trace = {
                "resolved_inputs": resolved_inputs,
                "output_mapping": out_map,
                "output_keys": sorted(output.keys()) if isinstance(output, dict) else [],
                "raw_output_keys": sorted(raw_output.keys()) if isinstance(raw_output, dict) else [],
            }

            self.harness.events.append(
                tid,
                "node_completed",
                node_name=nid,
                payload={"type": ntype, "output_keys": io_trace["output_keys"], "resolved_input_keys": sorted(resolved_inputs.keys())},
            )
            patch: CompiledWorkflowState = {
                "node_outputs": {nid: output},
                "node_statuses": {nid: "completed"},
                "node_io_traces": {nid: io_trace},
                "executed_order": [nid],
            }
            if ntype == "end":
                patch["final_output"] = {**(state.get("node_outputs") or {}), nid: output}
            return patch

        return _exec

    # ---------- Execution & Resume ----------
    def execute_workflow(
        self,
        workflow_id: str,
        inputs: dict[str, Any] | None = None,
        actor: str = "developer",
        project_id: str | None = None,
        repo_path: str = ".",
    ) -> dict[str, Any]:
        wf = self.get_workflow(workflow_id)
        if not wf:
            raise ValueError(f"Workflow '{workflow_id}' not found")
        compiled = self.compile_to_langgraph(wf["definition"])

        with self.harness.execution() as task_id:
            task, ctx = self.harness.create_task(
                task_id=task_id,
                workflow_type="custom_workflow",
                title=f"Workflow: {wf['name']}",
                actor=actor,
                project_id=project_id,
                repo_path=repo_path,
                input_payload={"workflow_id": workflow_id, "inputs": inputs or {}},
            )
            run_id = new_id("wfr")
            now = utc_now_iso()
            self.db.execute(
                """
                INSERT INTO workflow_runs (id, workflow_id, task_id, status, input_json, definition_json,
                                           workflow_version, output_json, node_states_json, created_at)
                VALUES (?, ?, ?, 'running', ?, ?, ?, '{}', '{}', ?)
                """,
                (run_id, workflow_id, ctx.task_id, to_json(inputs or {}), to_json(wf["definition"]), wf["version"], now),
            )

            init_state: CompiledWorkflowState = {
                "task_id": ctx.task_id,
                "workflow_id": workflow_id,
                "actor": actor,
                "repo_path": repo_path,
                "inputs": inputs or {},
                "node_outputs": {},
                "node_statuses": {},
                "node_io_traces": {},
                "executed_order": [],
                "paused_node": None,
                "approved_nodes": [],
                "final_output": {},
            }
            return self._run_compiled(run_id, workflow_id, ctx.task_id, compiled, init_state, wf["definition"])

    def resume_workflow_run(
        self, task_id: str, decision: str, reviewer: str = "tech-lead", comment: str = "",
        approval_id: str | None = None,
    ) -> dict[str, Any]:
        with self.harness.execution(task_id):
            run_row = self.db.fetchone("SELECT * FROM workflow_runs WHERE task_id = ?", (task_id,))
            if not run_row:
                raise ValueError(f"No workflow run found for task '{task_id}'")
            task = self.harness.get_task(task_id) or {}
            cp = task.get("checkpoint") or {}
            saved_state = dict(cp.get("state") or {})
            paused_node = cp.get("node_name")
            definition = from_json(run_row["definition_json"], {})
            if decision == "approved":
                if not definition:
                    raise ValueError("Cannot resume without a verified workflow snapshot")
                if (run_row["status"] != "waiting_approval" or not paused_node
                        or paused_node != task.get("pending_node") or paused_node != saved_state.get("paused_node")
                        or saved_state.get("task_id") != task_id or saved_state.get("workflow_id") != run_row["workflow_id"]
                        or not any(n["id"] == paused_node and n["type"] == "human_approval" for n in definition["nodes"])):
                    raise ValueError("Invalid workflow approval checkpoint")
                # Legacy checkpoints list the gate's successors, not the nodes
                # waiting to run. They must still resume at the gate itself.
                batch = saved_state.pop("resume_nodes", None)
                if batch is None:
                    batch = [paused_node]
                elif batch != cp.get("next_nodes"):
                    raise ValueError("Inconsistent workflow approval checkpoint")
                known = {n["id"] for n in definition["nodes"]}
                if (not isinstance(batch, list) or paused_node not in batch
                        or any(not isinstance(n, str) or n not in known or n in saved_state.get("node_outputs", {}) for n in batch)
                        or len(set(batch)) != len(batch)):
                    raise ValueError("Invalid pending workflow nodes")
                # Only committed decisions can authorize a gate. Compiling the
                # current one is safe because decide_approval must succeed below.
                approved = [a["node_name"] for a in task["approvals"] if a["status"] == "approved"]
                approved.append(paused_node)
                # Compile before consuming the approval, even if the editor has since
                # renamed, replaced or deleted the live definition.
                compiled = self.compile_to_langgraph(definition, start_node_override=batch, approved_nodes=tuple(approved))

            self.harness.decide_approval(
                task_id=task_id, decision=decision, reviewer=reviewer, comment=comment, approval_id=approval_id,
            )
            if decision == "rejected":
                return self.get_run(run_row["id"]) or {}

            saved_state["approved_nodes"] = approved
            saved_state["node_statuses"][paused_node] = "approved"
            saved_state["paused_node"] = None
            return self._run_compiled(run_row["id"], run_row["workflow_id"], task_id, compiled, saved_state, definition)

    def _run_compiled(
        self,
        run_id: str,
        workflow_id: str,
        task_id: str,
        compiled: Any,
        state: CompiledWorkflowState,
        definition: dict[str, Any],
    ) -> dict[str, Any]:
        try:
            gate = None
            if compiled.checkpointer is None:
                final_state = compiled.invoke(state)
            else:
                config = {"configurable": {"thread_id": task_id}}
                compiled.invoke(state, config)
                snapshot = compiled.get_state(config)
                # Persist plain workflow data only. A fresh worker can compile
                # another graph from the pinned definition and this batch.
                final_state = dict(snapshot.values)
                if snapshot.next:
                    gate = next(n for n in definition["nodes"] if n["type"] == "human_approval"
                                and n["id"] in snapshot.next and n["id"] not in final_state["approved_nodes"])
                    final_state["resume_nodes"] = list(snapshot.next)
                    final_state["paused_node"] = gate["id"]
                    final_state["node_statuses"][gate["id"]] = "waiting_approval"
            taken_edges = compute_taken_edges(definition, final_state.get("node_statuses", {}), dict(final_state))
            node_states_payload = {
                "statuses": final_state.get("node_statuses", {}),
                "taken_edges": taken_edges,
                "io_traces": final_state.get("node_io_traces", {}),
            }
            if gate is not None:
                self.db.execute(
                    "UPDATE workflow_runs SET output_json = ?, node_states_json = ? WHERE id = ?",
                    (to_json(final_state.get("node_outputs", {})), to_json(node_states_payload), run_id),
                )
                nid = gate["id"]
                reason = (gate.get("config") or {}).get("reason")
                self.harness.request_approval(
                    task_id=task_id, node_name=nid, state=final_state,
                    reason=reason or f"Workflow node '{gate.get('label', nid)}' requires human approval.",
                    requested_payload={"workflow_id": workflow_id, "node_id": nid, "node_outputs": final_state["node_outputs"]},
                    next_nodes=final_state["resume_nodes"],
                )
            else:
                with self.db.transaction(immediate=True) as conn:
                    self.harness.artifacts.create(
                        task_id=task_id, conn=conn,
                        artifact_type="workflow_output",
                        title=f"Workflow Run Output ({run_id})",
                        content=to_json(final_state.get("node_outputs", {})),
                        content_format="json",
                        metadata={"workflow_id": workflow_id, "run_id": run_id, "taken_edges": taken_edges},
                    )
                    self.harness.complete_in_transaction(conn, task_id, dict(final_state))
                    conn.execute(
                        "UPDATE workflow_runs SET status = 'completed', output_json = ?, node_states_json = ?, completed_at = ? WHERE id = ?",
                        (
                            to_json(final_state.get("node_outputs", {})),
                            to_json(node_states_payload),
                            utc_now_iso(),
                            run_id,
                        ),
                    )
        except Exception as exc:
            if (self.harness.get_task(task_id) or {}).get("status") != "running":
                return self.get_run(run_id) or {}
            self.harness.fail_task(task_id, dict(state), error=str(exc), node_name="workflow_runner")
            self.db.execute(
                "UPDATE workflow_runs SET status = 'failed', output_json = ?, completed_at = ? WHERE id = ?",
                (to_json({"error": str(exc)}), utc_now_iso(), run_id),
            )
        return self.get_run(run_id) or {}

    @staticmethod
    def _unpack_node_states(raw_json: str | None) -> tuple[dict[str, str], list[str], dict[str, Any]]:
        parsed = from_json(raw_json, {})
        if isinstance(parsed, dict) and "statuses" in parsed:
            return (
                dict(parsed.get("statuses") or {}),
                list(parsed.get("taken_edges") or []),
                dict(parsed.get("io_traces") or {}),
            )
        return (dict(parsed) if isinstance(parsed, dict) else {}, [], {})

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        row = self.db.fetchone("SELECT * FROM workflow_runs WHERE id = ?", (run_id,))
        if not row:
            return None
        task = self.harness.get_task(row["task_id"])
        statuses, taken_edges, io_traces = self._unpack_node_states(row["node_states_json"])
        return {
            "id": row["id"],
            "workflow_id": row["workflow_id"],
            "workflow_version": row["workflow_version"],
            "task_id": row["task_id"],
            "status": row["status"],
            "inputs": from_json(row["input_json"], {}),
            "outputs": from_json(row["output_json"], {}),
            "node_statuses": statuses,
            "taken_edges": taken_edges,
            "io_traces": io_traces,
            "task": task,
            "created_at": row["created_at"],
            "completed_at": row["completed_at"],
        }

    def list_runs(self, workflow_id: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
        if workflow_id:
            rows = self.db.fetchall(
                "SELECT * FROM workflow_runs WHERE workflow_id = ? ORDER BY created_at DESC LIMIT ?",
                (workflow_id, limit),
            )
        else:
            rows = self.db.fetchall("SELECT * FROM workflow_runs ORDER BY created_at DESC LIMIT ?", (limit,))
        results = []
        for r in rows:
            statuses, taken_edges, io_traces = self._unpack_node_states(r["node_states_json"])
            results.append(
                {
                    "id": r["id"],
                    "workflow_id": r["workflow_id"],
                    "task_id": r["task_id"],
                    "status": r["status"],
                    "inputs": from_json(r["input_json"], {}),
                    "outputs": from_json(r["output_json"], {}),
                    "node_statuses": statuses,
                    "taken_edges": taken_edges,
                    "io_traces": io_traces,
                    "created_at": r["created_at"],
                    "completed_at": r["completed_at"],
                }
            )
        return results
