from __future__ import annotations

import time
from typing import Any

from app.config import get_settings
from app.graphs.multi_agent_graph import MultiAgentOrchestrator
from app.graphs.workflow_compiler import WorkflowCompilerService
from app.persistence.db import Database, from_json, get_db, new_id, to_json, utc_now_iso
from app.providers.llm import LLMProvider
from app.providers.mcp import McpService


class BenchmarkEngine:
    """
    Comprehensive 5-suite Benchmark evaluator:
    - RAG: Chunk Gold Set (Chunk Hit, Recall@K, Precision@K, MRR)
    - LLM: Latency, fallback resilience, prompt versioning & A/B split observability
    - Workflow: Visual Workflow JSON validation, LangGraph compilation & execution
    - MCP: Server discovery & tool invocation latency/conformance
    - Multi-Agent: End-to-end multi-agent graph execution & artifact auditability
    """

    def __init__(
        self,
        db: Database | None = None,
        rag_service: Any | None = None,
        llm_provider: LLMProvider | None = None,
        workflow_service: WorkflowCompilerService | None = None,
        mcp_service: McpService | None = None,
        orchestrator: MultiAgentOrchestrator | None = None,
    ) -> None:
        self.db = db or get_db()
        self.rag = rag_service
        self.llm = llm_provider or LLMProvider(self.db)
        self.workflows = workflow_service
        self.mcp = mcp_service
        self.orchestrator = orchestrator
        self.settings = get_settings()

    def run(
        self,
        suite: str = "rag",
        collection: str = "gold_chunking",
        top_k: int = 3,
        gold_set_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        suites = ["rag", "llm", "workflow", "mcp", "multi_agent"] if suite == "all" else [suite]
        details: dict[str, Any] = {}
        summary: dict[str, Any] = {}

        for s in suites:
            if s == "rag":
                res = self._bench_rag(collection=collection, top_k=top_k, gold_set_ids=gold_set_ids)
                details["rag"] = res
                summary["rag"] = {
                    "chunk_hit_rate": res.get("chunk_hit_rate", 0.0),
                    "recall_at_k": res.get("recall_at_k", 0.0),
                    "precision_at_k": res.get("precision_at_k", 0.0),
                    "mrr": res.get("mrr", 0.0),
                    "total_queries": res.get("total_queries", 0),
                }
            elif s == "llm":
                res = self._bench_llm()
                details["llm"] = res
                summary["llm"] = res
            elif s == "workflow":
                res = self._bench_workflow()
                details["workflow"] = res
                summary["workflow"] = res
            elif s == "mcp":
                res = self._bench_mcp()
                details["mcp"] = res
                summary["mcp"] = res
            elif s == "multi_agent":
                res = self._bench_multi_agent()
                details["multi_agent"] = res
                summary["multi_agent"] = res

        run_id = new_id("bmk")
        now = utc_now_iso()
        self.db.execute(
            """
            INSERT INTO benchmark_runs (id, suite, collection, status, summary_json, details_json, created_at)
            VALUES (?, ?, ?, 'completed', ?, ?, ?)
            """,
            (run_id, suite, collection, to_json(summary), to_json(details), now),
        )
        return {
            "id": run_id,
            "suite": suite,
            "collection": collection,
            "status": "completed",
            "summary": summary,
            "details": details,
            "created_at": now,
        }

    def list_runs(self, suite: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
        if suite:
            rows = self.db.fetchall(
                "SELECT * FROM benchmark_runs WHERE suite = ? ORDER BY created_at DESC LIMIT ?",
                (suite, limit),
            )
        else:
            rows = self.db.fetchall("SELECT * FROM benchmark_runs ORDER BY created_at DESC LIMIT ?", (limit,))
        return [
            {
                "id": r["id"],
                "suite": r["suite"],
                "collection": r["collection"],
                "status": r["status"],
                "summary": from_json(r["summary_json"], {}),
                "details": from_json(r["details_json"], {}),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def _bench_rag(self, collection: str, top_k: int, gold_set_ids: list[str] | None) -> dict[str, Any]:
        if self.rag is None:
            return {"error": "RAG service unavailable", "recall_at_k": 0.0, "precision_at_k": 0.0, "mrr": 0.0}
        existing = self.rag.list_gold_sets(collection=collection)
        if not existing and not gold_set_ids:
            self.rag.load_default_gold_set(collection=collection)
        return self.rag.evaluate_gold_sets(collection=collection, top_k=top_k, gold_set_ids=gold_set_ids)

    def _bench_llm(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        normal = self.llm.complete("planner", "Benchmark normal completion latency", ab_seed="bench-a")
        fallback = self.llm.complete(
            "planner",
            "Benchmark fallback resilience",
            force_model="simulated-down-model",
            simulate_failure_models={"simulated-down-model"},
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        obs = self.llm.get_observability_summary()
        return {
            "normal_success": bool(normal.get("content")),
            "fallback_verified": bool(fallback.get("fallback_used")),
            "fallback_target_model": fallback.get("model"),
            "benchmark_latency_ms": elapsed_ms,
            "total_traces": obs["total_calls"],
            "overall_success_rate": obs["success_rate"],
            "overall_fallback_rate": obs["fallback_rate"],
            "total_cost_usd": obs["total_cost_usd"],
        }

    def _bench_workflow(self) -> dict[str, Any]:
        if self.workflows is None:
            return {"error": "Workflow service unavailable"}
        sample_def = {
            "nodes": [
                {"id": "start", "type": "start", "label": "Start", "config": {}},
                {"id": "cond", "type": "condition", "label": "Branch", "config": {"expression": "{{inputs.score}} >= 5"}},
                {"id": "end", "type": "end", "label": "End", "config": {}},
            ],
            "edges": [
                {"id": "e1", "source": "start", "target": "cond"},
                {"id": "e2", "source": "cond", "target": "end", "condition": "{{inputs.score}} >= 5"},
            ],
        }
        t0 = time.perf_counter()
        validation = self.workflows.validate_definition(sample_def)
        wf = self.workflows.create_workflow("Benchmark Ephemeral DAG", "Auto benchmark", sample_def)
        run = self.workflows.execute_workflow(wf["id"], inputs={"score": 8}, actor="benchmark")
        self.workflows.delete_workflow(wf["id"])
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "validation_passed": validation["valid"],
            "compile_and_run_status": run.get("status"),
            "executed_nodes": len(run.get("node_statuses", {})),
            "latency_ms": elapsed_ms,
        }

    def _bench_mcp(self) -> dict[str, Any]:
        if self.mcp is None:
            return {"error": "MCP service unavailable"}
        servers = self.mcp.list_servers()
        if not servers:
            return {"servers": 0, "tools_discovered": 0, "call_success": False}
        srv = servers[0]
        t0 = time.perf_counter()
        tools = self.mcp.discover_tools(srv["id"], auto_approve=True)
        res = self.mcp.invoke_tool(
            srv["id"],
            "repo_tree_summary",
            {"path": str(self.settings.project_root), "max_depth": 1},
            agent_code="benchmark",
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "server_name": srv["name"],
            "tools_discovered": len(tools),
            "call_success": res["status"] == "success",
            "latency_ms": elapsed_ms,
        }

    def _bench_multi_agent(self) -> dict[str, Any]:
        if self.orchestrator is None:
            return {"error": "Orchestrator unavailable"}
        t0 = time.perf_counter()
        task = self.orchestrator.start_task(
            workflow_type="architecture_governance",
            title="Benchmark Multi-Agent Governance Run",
            repo_path=str(self.settings.project_root),
            actor="benchmark",
            require_approval=False,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        state = task.get("state", {})
        messages = state.get("messages", [])
        upstream = [m for m in messages if m["role"] != "reporter"]
        report = "\n".join(artifact["content"] for artifact in task.get("artifacts", []))
        # Inclusion and traceability are observable. They do not score the correctness of opinions.
        return {
            "roles": list(dict.fromkeys(m["role"] for m in messages)),
            "upstream_messages": len(upstream),
            "messages_in_report": sum(
                bool(m["summary"]) and " ".join(m["summary"].splitlines()) in report for m in upstream
            ),
            "challenges": sum(m["kind"] == "challenge" for m in messages),
            "tool_calls": len(state.get("tool_results", [])),
            "fallbacks": sum(m["source"] == "fallback" for m in messages),
            "task_id": task.get("id"),
            "status": task.get("status"),
            "events_recorded": len(task.get("events", [])),
            "artifacts_generated": len(task.get("artifacts", [])),
            "latency_ms": elapsed_ms,
        }
