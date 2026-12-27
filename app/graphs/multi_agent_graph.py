from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.agents.code_reviewer import CodeReviewer
from app.agents.collaboration import (
    ROLE_CODES, WORKERS, agent_message, assignment_for, baseline_plan, handoff, model_info,
)
from app.agents.evidence_tools import execute_tool
from app.agents.learning_coach import LearningCoach
from app.agents.memory_agent import MemoryService
from app.agents.orchestrator_nodes import PlannerAgent, ReporterAgent, SupervisorAgent
from app.agents.project_analyzer import ProjectAnalyzer
from app.agents.rag_agent import RagAgent
from app.harness.runtime import HarnessRuntime
from app.providers.llm import LLMProvider


WORKER_KEYS = {"analyzer": "analysis", "reviewer": "review", "rag_agent": "rag_result", "onboarding": "onboarding"}
OUTPUT_KEYS = {**WORKER_KEYS, "planner": "plan", "supervisor": "supervision", "reporter": "report"}


class MultiAgentState(TypedDict, total=False):
    task_id: str
    workflow_type: str
    title: str
    actor: str
    project_id: str | None
    repo_path: str
    collection: str
    memory_scope_type: str
    memory_scope_id: str
    require_approval: bool
    input_payload: dict[str, Any]
    plan: dict[str, Any]
    analysis: dict[str, Any]
    review: dict[str, Any]
    rag_result: dict[str, Any]
    onboarding: dict[str, Any]
    supervision: dict[str, Any]
    approval_status: str
    approval_reviewer: str
    approval_comment: str
    paused_for_approval: bool
    report: dict[str, Any]
    completed_nodes: list[str]
    next_role: str
    round: int
    messages: list[dict[str, Any]]
    tool_results: list[dict[str, Any]]
    unresolved: bool


class MultiAgentOrchestrator:
    """
    Real LangGraph StateGraph orchestrator for DevStudio's 3 core business workflows:
    - pr_review
    - onboarding
    - architecture_governance
    Fully wired into HarnessRuntime for event timeline, checkpoints, artifacts,
    node-level human approval pause/resume, and node retry.
    """

    def __init__(
        self,
        harness: HarnessRuntime,
        llm_provider: LLMProvider,
        rag_service: Any | None = None,
        memory_service: MemoryService | None = None,
    ) -> None:
        self.harness = harness
        self.llm = llm_provider
        self.rag = rag_service
        self.memory = memory_service
        self.planner = PlannerAgent(llm_provider)
        self.analyzer = ProjectAnalyzer(llm_provider)
        self.reviewer = CodeReviewer(llm_provider)
        self.rag_agent = RagAgent(rag_service=rag_service, memory_service=memory_service, llm_provider=llm_provider)
        self.coach = LearningCoach(
            llm_provider=llm_provider,
            analyzer=self.analyzer,
            rag_service=rag_service,
            memory_service=memory_service,
        )
        self.supervisor = SupervisorAgent(llm_provider, policy_engine=harness.policy)
        self.reporter = ReporterAgent(llm_provider)

    def _run_worker(self, role: str, state: MultiAgentState) -> tuple[dict[str, Any], str, dict[str, Any]]:
        inp = state["input_payload"]
        tid = state["task_id"]
        context = handoff(state, role)
        if role == "analyzer":
            result = self.analyzer.analyze(
                repo_path=state["repo_path"], team_standards=inp.get("team_standards"),
                focus_areas=inp.get("focus_areas"), task_id=tid, context=context,
            )
            return result, result["llm_synthesis"], {
                "total_files": result["summary"]["total_files"], "findings": len(result["findings"]),
                "risk_score": result["summary"]["risk_score"],
            }
        if role == "reviewer":
            result = self.reviewer.review(
                repo_path=state["repo_path"], diff_text=inp.get("diff_text", ""),
                base_branch=inp.get("base_branch", "main"), target_branch=inp.get("target_branch", "HEAD"),
                task_id=tid, context=context,
            )
            summary = result["llm_review"] or result.get("diff_error") or "没有可审查的变更。"
            return result, summary, {
                "verdict": result["verdict"], "risk_score": result["risk_score"],
                "findings": len(result["findings"]), "test_gaps": len(result["test_gaps"]),
            }
        if role == "onboarding":
            result = self.coach.build_onboarding_kit(
                repo_path=state["repo_path"], learning_goal=inp.get("learning_goal") or "理解系统架构与核心模块",
                experience_level=inp.get("experience_level", "mid"), analysis=state["analysis"],
                task_id=tid, context=context,
            )
            return result, result["architecture_tour"], {
                "handbook_modules": len(result["module_handbook"]), "phases": len(result["learning_plan"]),
            }
        if state["workflow_type"] == "pr_review":
            symbols = state.get("review", {}).get("changed_symbols", [])
            query = "PR review standards risks " + " ".join((symbols or inp.get("team_standards") or [])[:6])
        elif state["workflow_type"] == "onboarding":
            query = inp.get("learning_goal") or "system architecture onboarding overview"
        else:
            query = "architecture governance standards " + " ".join(inp.get("focus_areas", []))
        result = self.rag_agent.run(
            query=query, collection=state["collection"], actor=state["actor"],
            memory_scope_type=state["memory_scope_type"], memory_scope_id=state["memory_scope_id"],
            top_k=5, task_id=tid, context=context,
        )
        return result, result["synthesis"], {"hits": len(result["hits"]), "memories": len(result["memories"])}

    def _respond_to_challenge(self, role: str, state: MultiAgentState) -> dict[str, Any]:
        # Re-examine the original, immutable findings. Never re-read a branch that may
        # have moved while an approval or an external model request was pending.
        challenge = state["supervision"]
        findings = state.get("review", {}).get("findings", []) + state["analysis"].get("findings", [])
        evidence = [{"title": f["title"], "recommendation": f["recommendation"]} for f in findings[:8]]
        prompt = (
            f"请复核你此前的意见并回应以下问题。引证具体依据，说明应修正或保留哪些结论。\n"
            f"问题：{challenge['question']}\n原始发现：{evidence}" + handoff(state, role)
        )
        insufficient = "缺少支持进一步判断的证据，建议人工核查。"
        local = insufficient
        review = state.get("review", {})
        critical = [f for f in review.get("findings", []) if f["severity"] == "critical"]
        cycles = state["analysis"]["dependency_graph"]["cycles"]
        if role == "reviewer" and critical:
            issue = critical[0]
            local = (f"复核 {issue['file']} 的 {issue['id']}，确认存在严重风险。"
                     f"需验证 {len(review['impacted_callers'])} 个潜在调用方并核对 {len(review['test_gaps'])} 处测试缺口。"
                     + issue["recommendation"])
        elif role == "analyzer" and cycles:
            local = "确认依赖环 " + " → ".join(cycles[0]) + "。建议先将共享接口提取到独立模块。"
        result = self.llm.complete(ROLE_CODES.get(role, role), prompt, task_id=state["task_id"], local_response=local)
        return {"summary": result["content"], "unresolved": result["content"] == insufficient, **model_info(result)}

    def _build_graph(self, start_from: str = "planner", current: dict[str, str] | None = None):
        current = current if current is not None else {"node": start_from}
        builder = StateGraph(MultiAgentState)

        def finish(
            state: MultiAgentState, message: dict[str, Any], next_role: str,
            payload: dict[str, Any], tool_request: dict[str, Any] | None = None,
        ) -> MultiAgentState:
            role = message["role"]
            state["messages"] = [*state.get("messages", []), message]
            state["completed_nodes"] = [*state["completed_nodes"], role]
            state["next_role"] = next_role
            tool = None
            if tool_request and tool_request.get("tool"):
                tool = execute_tool(tool_request["tool"], state, tool_request.get("query", ""), self.rag)
                tool.update(role=role, round=message["round"])
                state["tool_results"] = [*state.get("tool_results", []), tool]
            self.harness.record_node_completion(
                state["task_id"], role, state, payload, next_nodes=[next_role],
                agent_message=message, agent_tool=tool,
            )
            return state

        def node_planner(state: MultiAgentState) -> MultiAgentState:
            plan = self.planner.plan(state["workflow_type"], state["title"], state["input_payload"], state["task_id"])
            roles = [job["role"] for job in plan["assignments"]]
            message = agent_message(state, "planner", plan, plan["rationale"], "plan", roles + ["supervisor", "reporter"])
            message["assignments"] = plan["assignments"]
            return finish({**state, "plan": plan}, message, roles[0],
                          {"steps": plan["steps"], "trace_id": plan["llm_trace_id"]})

        def worker(role: str, state: MultiAgentState) -> MultiAgentState:
            if state["round"] > 1:
                response = self._respond_to_challenge(role, state)
                message = agent_message(state, role, response, response["summary"], "opinion", ["supervisor", "reporter"])
                return finish({**state, "unresolved": response["unresolved"]}, message, "supervisor",
                              {"revision": True, "trace_id": message["trace_id"]})
            result, summary, payload = self._run_worker(role, state)
            order = [job["role"] for job in state["plan"]["assignments"]]
            recipients = order[order.index(role) + 1:] + ["supervisor", "reporter"]
            message = agent_message(state, role, result, summary, "opinion", recipients)
            updated = {**state, WORKER_KEYS[role]: result}
            return finish(updated, message, recipients[0], payload, assignment_for(state, role))

        def node_supervisor(state: MultiAgentState) -> MultiAgentState:
            sup = self.supervisor.supervise(state)
            revising = sup["action"] == "revise"
            self.harness.events.append(state["task_id"], "policy_checked", node_name="supervisor",
                                       payload=sup["policy_decision"])
            updated = {**state, "supervision": sup}
            if revising:
                next_role = sup["target"]
                updated["round"] = state["round"] + 1
                message = agent_message(state, "supervisor", sup, sup["summary"] + " " + sup["question"],
                                        "challenge", [next_role, "reporter"])
            else:
                next_role = "approval_gate" if sup["requires_approval"] else "reporter"
                message = agent_message(state, "supervisor", sup, sup["summary"], "decision", ["reporter"])
            return finish(updated, message, next_role, {
                "risk_score": sup["risk_score"], "requires_approval": sup["requires_approval"], "action": sup["action"],
            }, sup if revising else None)

        def node_approval_gate(state: MultiAgentState) -> MultiAgentState:
            sup = state["supervision"]
            reasons = sup["policy_decision"]["reasons"] or ["报告生成前需要人工审批。"]
            paused = {**state, "paused_for_approval": True, "next_role": "reporter"}
            self.harness.request_approval(
                task_id=state["task_id"], node_name="approval_gate",
                reason=sup.get("approval_reason") or "；".join(reasons), state=paused,
                requested_payload={"workflow_type": state["workflow_type"], "risk_score": sup["risk_score"],
                                   "total_findings": sup["total_findings"]},
                next_nodes=["reporter"],
            )
            return paused

        def node_reporter(state: MultiAgentState) -> MultiAgentState:
            self._check_report_ready(state)
            rep = self.reporter.build_report(dict(state), task_id=state["task_id"])
            message = agent_message(state, "reporter", rep, rep["summary"], "report", [])
            return {**state, "report": rep, "paused_for_approval": False, "next_role": "",
                    "messages": [*state.get("messages", []), message],
                    "completed_nodes": [*state["completed_nodes"], "reporter"]}

        def track(name: str, fn):
            def wrapped(state: MultiAgentState) -> MultiAgentState:
                current["node"] = name
                self.harness.events.append(state["task_id"], "node_entered", node_name=name,
                                           actor=state.get("actor", "system"), payload={"round": state["round"]})
                return fn(state)
            return wrapped

        # LangGraph 0.3 reserves state keys such as "onboarding" for channels.
        routes = {role: "learning_step" if role == "onboarding" else role for role in WORKER_KEYS}
        builder.add_node("planner", track("planner", node_planner))
        for role, node in routes.items():
            builder.add_node(node, track(role, partial(worker, role)))
        builder.add_node("supervisor", track("supervisor", node_supervisor))
        builder.add_node("approval_gate", track("approval_gate", node_approval_gate))
        builder.add_node("reporter", track("reporter", node_reporter))
        builder.add_edge(START, routes.get(start_from, start_from))

        def next_node(state: MultiAgentState) -> str:
            return state["next_role"]

        builder.add_conditional_edges("planner", next_node, routes)
        for role, node in routes.items():
            others = {key: val for key, val in routes.items() if key != role}
            builder.add_conditional_edges(node, next_node, {**others, "supervisor": "supervisor"})
        builder.add_conditional_edges("supervisor", next_node, {
            **routes, "approval_gate": "approval_gate", "reporter": "reporter",
        })
        builder.add_edge("approval_gate", END)
        builder.add_edge("reporter", END)
        return builder.compile()

    def start_task(
        self,
        workflow_type: str,
        title: str,
        repo_path: str,
        actor: str = "developer",
        project_id: str | None = None,
        collection: str = "default",
        memory_scope_type: str = "project",
        memory_scope_id: str = "default",
        require_approval: bool = False,
        input_payload: dict[str, Any] | None = None,
        on_started: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        with self.harness.execution() as task_id:
            task, ctx = self.harness.create_task(
                task_id=task_id,
                workflow_type=workflow_type,
                title=title or f"{workflow_type} - {repo_path}",
                actor=actor,
                project_id=project_id,
                repo_path=repo_path,
                collection=collection,
                memory_scope_type=memory_scope_type,
                memory_scope_id=memory_scope_id,
                require_approval=require_approval,
                input_payload=input_payload,
            )
            if on_started is not None:
                on_started(task)
            init_state: MultiAgentState = {
                "task_id": ctx.task_id,
                "workflow_type": workflow_type,
                "title": ctx.title,
                "actor": actor,
                "project_id": project_id,
                "repo_path": repo_path,
                "collection": collection,
                "memory_scope_type": memory_scope_type,
                "memory_scope_id": memory_scope_id,
                "require_approval": require_approval,
                "input_payload": input_payload or {},
                "completed_nodes": [],
                "paused_for_approval": False,
            }
            return self._run_graph(ctx.task_id, init_state, start_from="planner")

    def resume_after_approval(
        self, task_id: str, decision: str, reviewer: str = "tech-lead", comment: str = "",
        approval_id: str | None = None,
    ) -> dict[str, Any]:
        with self.harness.execution(task_id):
            self.harness.decide_approval(
                task_id=task_id, decision=decision, reviewer=reviewer, comment=comment, approval_id=approval_id,
            )
            task = self.harness.get_task(task_id)
            if not task:
                raise ValueError(f"Task '{task_id}' not found")
            if decision == "rejected":
                return task
            cp = task.get("checkpoint") or {}
            state = dict(cp.get("state") or task.get("state") or {})
            state["approval_status"] = "approved"
            state["approval_reviewer"] = reviewer
            state["approval_comment"] = comment
            state["paused_for_approval"] = False
            next_nodes = cp.get("next_nodes") or ["reporter"]
            start_from = next_nodes[0] if next_nodes else "reporter"
            return self._run_graph(task_id, state, start_from=start_from)

    @staticmethod
    def _check_report_ready(state: MultiAgentState) -> None:
        supervision = state.get("supervision")
        if not supervision or supervision.get("action") == "revise":
            raise ValueError("A final supervisor decision is required before publishing")
        if (state.get("require_approval") or supervision.get("requires_approval")) and state.get("approval_status") != "approved":
            raise ValueError("Report requires human approval")

    @staticmethod
    def _rewind(state: MultiAgentState, target: str) -> None:
        """Keep the dependency prefix only. Earlier attempts remain in the event log."""
        roles = [item["role"] for item in state.get("plan", {}).get("assignments", [])]
        order = ["planner", *(roles or WORKERS[state["workflow_type"]]), "supervisor", "reporter"]
        prefix = order[:order.index(target)]
        if not set(prefix).issubset(state.get("completed_nodes", [])):
            raise ValueError("Retry cannot skip unfinished nodes")
        for role in order[len(prefix):]:
            state.pop(OUTPUT_KEYS[role], None)
        for key in ("approval_status", "approval_reviewer", "approval_comment"):
            state.pop(key, None)
        state["round"] = 1
        state["unresolved"] = False
        state["completed_nodes"] = prefix
        for name in ("messages", "tool_results"):
            state[name] = [item for item in state.get(name, []) if item["role"] in prefix and item["round"] == 1]

    def retry_task(self, task_id: str, node_name: str | None = None, actor: str = "developer") -> dict[str, Any]:
        with self.harness.execution(task_id):
            task = self.harness.get_task(task_id)
            if not task:
                raise ValueError(f"Task '{task_id}' not found")
            if task.get("workflow_type") == "custom_workflow":
                raise ValueError("Custom workflow tasks cannot be retried from the business graph")
            if task.get("status") in {"waiting_approval", "rejected"}:
                raise ValueError("Retry cannot bypass a pending or rejected approval")
            if any(item.get("status") == "pending" for item in task.get("approvals") or []):
                raise ValueError("Retry cannot bypass a pending approval")
            if task.get("status") not in {"failed", "completed"}:
                raise ValueError("Only failed or completed tasks can be retried")
            cp = task.get("checkpoint") or {}
            state = dict(cp.get("state") or task.get("state") or {})
            live = task.get("state") or {}
            for key in ("approval_status", "approval_reviewer", "approval_comment"):
                if live.get(key):
                    state[key] = live[key]
            if not state:
                raise ValueError("Task has no resumable state")
            allowed = {"planner", "supervisor", "reporter", *WORKERS[task["workflow_type"]]}
            failed_node = task.get("pending_node") if task["status"] == "failed" else None
            if failed_node == "approval_gate":
                allowed.add("approval_gate")
            target = node_name or failed_node or "reporter"
            if target not in allowed:
                raise ValueError(f"Node '{target}' cannot be retried for this workflow")
            if target == "reporter":
                self._check_report_ready(state)
                state.pop("report", None)
                state["messages"] = [m for m in state.get("messages", []) if m["role"] != "reporter"]
                state["completed_nodes"] = [n for n in state.get("completed_nodes", []) if n != "reporter"]
            elif target != failed_node:
                self._rewind(state, target)
            state["paused_for_approval"] = False
            state["next_role"] = target
            self.harness.begin_retry(task_id, target, state, actor)
            return self._run_graph(task_id, state, start_from=target)

    def _publish_report(self, task_id: str, state: MultiAgentState) -> None:
        # A crash must never leave a published report on a retryable task.
        rep = state["report"]
        with self.harness.db.transaction(immediate=True) as conn:
            art = self.harness.artifacts.create(
                task_id=task_id,
                project_id=state.get("project_id"),
                artifact_type=f"{state['workflow_type']}_report",
                title=rep["title"],
                content=rep["markdown"],
                content_format="markdown",
                metadata={"workflow_type": state["workflow_type"], "trace_id": rep["llm_trace_id"]},
                conn=conn,
            )
            self.harness.events.append_in_transaction(
                conn, task_id, "agent_message", node_name="reporter", payload=state["messages"][-1],
            )
            self.harness.events.append_in_transaction(
                conn, task_id, "artifact_created", node_name="reporter",
                payload={"artifact_id": art["id"], "title": art["title"]},
            )
            self.harness.events.append_in_transaction(
                conn, task_id, "node_completed", node_name="reporter", payload={"artifact_id": art["id"]},
            )
            self.harness.complete_in_transaction(conn, task_id, dict(state))

    def _run_graph(self, task_id: str, state: MultiAgentState, start_from: str) -> dict[str, Any]:
        current = {"node": start_from}
        try:
            state.setdefault("round", 1)
            state.setdefault("input_payload", {})
            if start_from != "planner" and not state.get("plan", {}).get("assignments"):
                # Checkpoints from pre-collaboration builds contain only static steps.
                state["plan"] = baseline_plan(state["workflow_type"], {}).model_dump()
            graph = self._build_graph(start_from=start_from, current=current)
            final_state = graph.invoke(state)
            if not final_state.get("paused_for_approval"):
                self._publish_report(task_id, final_state)
        except Exception as exc:
            latest = self.harness.get_task(task_id) or {}
            # A node can raise after its transaction committed. Respect the durable
            # handoff and never overwrite a pending approval or a published report.
            if latest.get("status") != "running":
                return latest
            checkpoint_state = dict(latest.get("state") or state)
            pending = checkpoint_state.get("next_role") or current["node"]
            self.harness.fail_task(task_id, checkpoint_state, error=str(exc), node_name=pending)
        return self.harness.get_task(task_id) or {}
