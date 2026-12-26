from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.agents.code_reviewer import CodeReviewer
from app.agents.learning_coach import LearningCoach
from app.agents.memory_agent import MemoryService
from app.agents.orchestrator_nodes import PlannerAgent, ReporterAgent, SupervisorAgent
from app.agents.project_analyzer import ProjectAnalyzer
from app.agents.rag_agent import RagAgent
from app.harness.runtime import HarnessRuntime
from app.providers.llm import LLMProvider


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

    def _build_graph(self, start_from: str = "planner", current: dict[str, str] | None = None):
        current = current if current is not None else {"node": start_from}
        builder = StateGraph(MultiAgentState)

        def node_planner(state: MultiAgentState) -> MultiAgentState:
            tid = state["task_id"]
            self.harness.events.append(tid, "node_entered", node_name="planner", actor=state.get("actor", "system"))
            plan = self.planner.plan(
                workflow_type=state["workflow_type"],
                title=state["title"],
                input_payload=state.get("input_payload", {}),
                task_id=tid,
            )
            completed = list(state.get("completed_nodes", [])) + ["planner"]
            self.harness.events.append(
                tid,
                "node_completed",
                node_name="planner",
                payload={"steps": plan["steps"], "trace_id": plan["llm_trace_id"]},
            )
            new_state = {**state, "plan": plan, "completed_nodes": completed}
            self.harness.save_checkpoint(tid, "planner", new_state, next_nodes=["analyzer"])
            return new_state

        def node_analyzer(state: MultiAgentState) -> MultiAgentState:
            tid = state["task_id"]
            self.harness.events.append(tid, "node_entered", node_name="analyzer")
            inp = state.get("input_payload", {})
            analysis = self.analyzer.analyze(
                repo_path=state.get("repo_path", "."),
                team_standards=inp.get("team_standards"),
                focus_areas=inp.get("focus_areas"),
                task_id=tid,
            )
            completed = list(state.get("completed_nodes", [])) + ["analyzer"]
            self.harness.events.append(
                tid,
                "node_completed",
                node_name="analyzer",
                payload={
                    "total_files": analysis["summary"]["total_files"],
                    "findings": len(analysis["findings"]),
                    "risk_score": analysis["summary"]["risk_score"],
                },
            )
            new_state = {**state, "analysis": analysis, "completed_nodes": completed}
            self.harness.save_checkpoint(tid, "analyzer", new_state)
            return new_state

        def node_reviewer(state: MultiAgentState) -> MultiAgentState:
            tid = state["task_id"]
            self.harness.events.append(tid, "node_entered", node_name="reviewer")
            inp = state.get("input_payload", {})
            review = self.reviewer.review(
                repo_path=state.get("repo_path", "."),
                diff_text=inp.get("diff_text", ""),
                base_branch=inp.get("base_branch", "main"),
                target_branch=inp.get("target_branch", "HEAD"),
                task_id=tid,
            )
            completed = list(state.get("completed_nodes", [])) + ["reviewer"]
            self.harness.events.append(
                tid,
                "node_completed",
                node_name="reviewer",
                payload={
                    "verdict": review["verdict"],
                    "risk_score": review["risk_score"],
                    "findings": len(review["findings"]),
                    "test_gaps": len(review["test_gaps"]),
                },
            )
            new_state = {**state, "review": review, "completed_nodes": completed}
            self.harness.save_checkpoint(tid, "reviewer", new_state)
            return new_state

        def node_rag_agent(state: MultiAgentState) -> MultiAgentState:
            tid = state["task_id"]
            self.harness.events.append(tid, "node_entered", node_name="rag_agent")
            wf = state["workflow_type"]
            inp = state.get("input_payload", {})
            if wf == "pr_review":
                syms = (state.get("review") or {}).get("changed_symbols", [])
                query = f"PR review standards risks {' '.join(syms[:6])}"
            elif wf == "onboarding":
                query = inp.get("learning_goal", "system architecture onboarding overview")
            else:
                query = f"architecture governance standards {' '.join(inp.get('focus_areas', []))}"
            rag_res = self.rag_agent.run(
                query=query,
                collection=state.get("collection", "default"),
                actor=state.get("actor", "*"),
                memory_scope_type=state.get("memory_scope_type", "project"),
                memory_scope_id=state.get("memory_scope_id", "default"),
                top_k=5,
                task_id=tid,
            )
            completed = list(state.get("completed_nodes", [])) + ["rag_agent"]
            self.harness.events.append(
                tid,
                "node_completed",
                node_name="rag_agent",
                payload={"hits": len(rag_res["hits"]), "memories": len(rag_res["memories"])},
            )
            new_state = {**state, "rag_result": rag_res, "completed_nodes": completed}
            self.harness.save_checkpoint(tid, "rag_agent", new_state)
            return new_state

        def node_onboarding(state: MultiAgentState) -> MultiAgentState:
            tid = state["task_id"]
            self.harness.events.append(tid, "node_entered", node_name="onboarding")
            inp = state.get("input_payload", {})
            kit = self.coach.build_onboarding_kit(
                repo_path=state.get("repo_path", "."),
                learning_goal=inp.get("learning_goal", "Understand architecture and core modules"),
                experience_level=inp.get("experience_level", "mid"),
                analysis=state.get("analysis"),
                task_id=tid,
            )
            completed = list(state.get("completed_nodes", [])) + ["onboarding"]
            self.harness.events.append(
                tid,
                "node_completed",
                node_name="onboarding",
                payload={"handbook_modules": len(kit["module_handbook"]), "phases": len(kit["learning_plan"])},
            )
            new_state = {**state, "onboarding": kit, "completed_nodes": completed}
            self.harness.save_checkpoint(tid, "onboarding", new_state)
            return new_state

        def node_supervisor(state: MultiAgentState) -> MultiAgentState:
            tid = state["task_id"]
            self.harness.events.append(tid, "node_entered", node_name="supervisor")
            sup = self.supervisor.supervise(
                workflow_type=state["workflow_type"],
                require_approval=bool(state.get("require_approval", False)),
                analysis=state.get("analysis"),
                review=state.get("review"),
                rag_result=state.get("rag_result"),
                task_id=tid,
            )
            completed = list(state.get("completed_nodes", [])) + ["supervisor"]
            self.harness.events.append(
                tid,
                "policy_checked",
                node_name="supervisor",
                payload=sup["policy_decision"],
            )
            self.harness.events.append(
                tid,
                "node_completed",
                node_name="supervisor",
                payload={"risk_score": sup["risk_score"], "requires_approval": sup["requires_approval"]},
            )
            new_state = {**state, "supervision": sup, "completed_nodes": completed}
            self.harness.save_checkpoint(tid, "supervisor", new_state)
            return new_state

        def node_approval_gate(state: MultiAgentState) -> MultiAgentState:
            tid = state["task_id"]
            sup = state.get("supervision") or {}
            reasons = sup.get("policy_decision", {}).get("reasons") or ["Human approval requested before finalizing report."]
            new_state = {**state, "paused_for_approval": True}
            self.harness.request_approval(
                task_id=tid,
                node_name="approval_gate",
                reason="; ".join(reasons),
                state=dict(new_state),
                requested_payload={
                    "workflow_type": state["workflow_type"],
                    "risk_score": sup.get("risk_score", 0.0),
                    "total_findings": sup.get("total_findings", 0),
                },
                next_nodes=["reporter"],
            )
            return new_state

        def node_reporter(state: MultiAgentState) -> MultiAgentState:
            tid = state["task_id"]
            self.harness.events.append(tid, "node_entered", node_name="reporter")
            rep = self.reporter.build_report(dict(state), task_id=tid)
            completed = list(state.get("completed_nodes", [])) + ["reporter"]
            return {**state, "report": rep, "paused_for_approval": False, "completed_nodes": completed}

        def track(name: str, fn):
            def wrapped(state: MultiAgentState) -> MultiAgentState:
                current["node"] = name
                return fn(state)
            return wrapped

        builder.add_node("planner", track("planner", node_planner))
        builder.add_node("analyzer", track("analyzer", node_analyzer))
        builder.add_node("reviewer", track("reviewer", node_reviewer))
        builder.add_node("rag_agent", track("rag_agent", node_rag_agent))
        # LangGraph 0.3 reserves state keys such as "onboarding" for channels.
        builder.add_node("learning_step", track("onboarding", node_onboarding))
        builder.add_node("supervisor", track("supervisor", node_supervisor))
        builder.add_node("approval_gate", track("approval_gate", node_approval_gate))
        builder.add_node("reporter", track("reporter", node_reporter))

        builder.add_edge(START, "learning_step" if start_from == "onboarding" else start_from)
        builder.add_edge("planner", "analyzer")

        def after_analyzer(state: MultiAgentState) -> str:
            if state["workflow_type"] == "pr_review":
                return "reviewer"
            return "rag_agent"

        builder.add_conditional_edges(
            "analyzer",
            after_analyzer,
            {"reviewer": "reviewer", "rag_agent": "rag_agent"},
        )
        builder.add_edge("reviewer", "rag_agent")

        def after_rag(state: MultiAgentState) -> str:
            if state["workflow_type"] == "onboarding":
                return "onboarding"
            return "supervisor"

        builder.add_conditional_edges(
            "rag_agent",
            after_rag,
            {"onboarding": "learning_step", "supervisor": "supervisor"},
        )
        builder.add_edge("learning_step", "supervisor")

        def after_supervisor(state: MultiAgentState) -> str:
            sup = state.get("supervision") or {}
            if sup.get("requires_approval") and state.get("approval_status") != "approved":
                return "approval_gate"
            return "reporter"

        builder.add_conditional_edges(
            "supervisor",
            after_supervisor,
            {"approval_gate": "approval_gate", "reporter": "reporter"},
        )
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
            allowed = {
                "pr_review": {"planner", "analyzer", "reviewer", "rag_agent", "supervisor", "reporter"},
                "onboarding": {"planner", "analyzer", "rag_agent", "onboarding", "supervisor", "reporter"},
                "architecture_governance": {"planner", "analyzer", "rag_agent", "supervisor", "reporter"},
            }.get(task.get("workflow_type"), set())
            if node_name:
                target = node_name
            elif task.get("status") == "failed":
                target = task.get("pending_node") or cp.get("node_name") or "planner"
            else:
                target = "reporter"
            if target not in allowed:
                raise ValueError(f"Node '{target}' cannot be retried for this workflow")
            self.harness.record_retry(task_id, target, actor=actor)
            self.harness.update_state(task_id, state=state, status="running", pending_node=None, error=None)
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
            graph = self._build_graph(start_from=start_from, current=current)
            final_state = graph.invoke(state)
            if not final_state.get("paused_for_approval"):
                self._publish_report(task_id, final_state)
        except Exception as exc:
            latest = self.harness.get_task(task_id) or {}
            checkpoint_state = dict((latest.get("checkpoint") or {}).get("state") or state)
            self.harness.fail_task(task_id, checkpoint_state, error=str(exc), node_name=current["node"])
        return self.harness.get_task(task_id) or {}
