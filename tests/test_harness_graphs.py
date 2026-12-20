from __future__ import annotations

from pathlib import Path

from app.agents.memory_agent import MemoryService
from app.graphs.multi_agent_graph import MultiAgentOrchestrator
from app.graphs.workflow_compiler import WorkflowCompilerService
from app.harness.runtime import HarnessRuntime
from app.persistence.db import Database
from app.providers.llm import LLMProvider
from app.providers.rag import RagService


def test_multi_agent_graph_approval_checkpoint_resume_and_retry(tmp_path: Path) -> None:
    db = Database(tmp_path / "graphs.db")
    llm = LLMProvider(db=db)
    rag = RagService(db=db, llm_provider=llm)
    mem = MemoryService(db=db, llm_provider=llm, rag_service=rag)
    harness = HarnessRuntime(db=db)
    orch = MultiAgentOrchestrator(harness=harness, llm_provider=llm, rag_service=rag, memory_service=mem)

    (tmp_path / "sample.py").write_text("def greet(name: str) -> str:\n    return f'hi {name}'\n", encoding="utf-8")

    # 1. Start PR review with explicit approval gate -> pauses at approval_gate
    task = orch.start_task(
        workflow_type="pr_review",
        title="Audit PR #42",
        repo_path=str(tmp_path),
        actor="alice",
        require_approval=True,
        input_payload={
            "diff_text": "+++ b/sample.py\n+def greet(name):\n+    return name\n",
        },
    )
    assert task["status"] == "waiting_approval"
    assert task["pending_node"] == "approval_gate"
    assert any(e["event_type"] == "approval_requested" for e in task["events"])
    assert any(e["event_type"] == "checkpoint_saved" for e in task["events"])

    # 2. Approve & resume -> completes reporter and generates markdown artifact
    resumed = orch.resume_after_approval(task["id"], decision="approved", reviewer="lead-bob", comment="LGTM")
    assert resumed["status"] == "completed"
    assert any(e["event_type"] == "approval_granted" for e in resumed["events"])
    assert any(e["event_type"] == "task_resumed" for e in resumed["events"])
    assert len(resumed["artifacts"]) >= 1
    assert "PR 变更风险审查结论" in resumed["artifacts"][0]["content"]

    # 3. Retry node emits node_retried event and finishes cleanly
    retried = orch.retry_task(task["id"], node_name="reporter", actor="alice")
    assert retried["status"] == "completed"
    assert any(e["event_type"] == "node_retried" for e in retried["events"])

    # 4. Onboarding workflow runs end-to-end without pause
    onb = orch.start_task(
        workflow_type="onboarding",
        title="New Hire Onboarding",
        repo_path=str(tmp_path),
        require_approval=False,
        input_payload={"learning_goal": "Learn sample module", "experience_level": "mid"},
    )
    assert onb["status"] == "completed"
    assert len(onb["artifacts"]) == 1
    assert "项目入职与架构导览" in onb["artifacts"][0]["content"]


def test_visual_workflow_compiler_parallel_condition_io_mapping_and_approval(tmp_path: Path) -> None:
    db = Database(tmp_path / "wf.db")
    llm = LLMProvider(db=db)
    rag = RagService(db=db, llm_provider=llm)
    harness = HarnessRuntime(db=db)
    compiler = WorkflowCompilerService(db=db, harness=harness, llm_provider=llm, rag_service=rag)

    rag.ingest_document(
        collection="norms",
        source_path="rules.md",
        content="# Review Rules\nAlways require human sign-off when risk score exceeds 0.5.",
    )

    # Validation catches cycles
    cyclic = {
        "nodes": [
            {"id": "start", "type": "start", "label": "Start"},
            {"id": "a", "type": "condition", "label": "A"},
            {"id": "b", "type": "condition", "label": "B"},
        ],
        "edges": [
            {"id": "e1", "source": "start", "target": "a"},
            {"id": "e2", "source": "a", "target": "b"},
            {"id": "e3", "source": "b", "target": "a"},
        ],
    }
    assert compiler.validate_definition(cyclic)["valid"] is False

    # Parallel fan-out + condition branch + human approval gate + resume
    definition = {
        "nodes": [
            {"id": "start", "type": "start", "label": "Start", "config": {}},
            {
                "id": "rag_step",
                "type": "rag_query",
                "label": "Fetch Norms",
                "config": {"collection": "norms", "query": "{{inputs.topic}}", "top_k": 2},
            },
            {
                "id": "analyze_step",
                "type": "agent",
                "label": "Analyze",
                "config": {"agent_type": "analyzer"},
            },
            {
                "id": "branch",
                "type": "condition",
                "label": "Score Check",
                "config": {"expression": "{{inputs.severity}} == high"},
            },
            {
                "id": "gate",
                "type": "human_approval",
                "label": "Lead Approval",
                "config": {"reason": "High severity change requires sign-off"},
            },
            {"id": "end", "type": "end", "label": "End", "config": {}},
        ],
        "edges": [
            {"id": "e1", "source": "start", "target": "rag_step"},
            {"id": "e2", "source": "start", "target": "analyze_step"},
            {"id": "e3", "source": "rag_step", "target": "branch"},
            {"id": "e4", "source": "analyze_step", "target": "branch"},
            {"id": "e5", "source": "branch", "target": "gate", "condition": "{{inputs.severity}} == high"},
            {"id": "e6", "source": "branch", "target": "end", "condition": "{{inputs.severity}} != high"},
            {"id": "e7", "source": "gate", "target": "end"},
        ],
    }

    wf = compiler.create_workflow("Parallel + Gate", "Test DAG", definition)
    assert wf["validation"]["valid"] is True

    # Run with severity=high -> pauses at human_approval
    run = compiler.execute_workflow(wf["id"], inputs={"topic": "sign-off", "severity": "high"}, repo_path=str(tmp_path))
    assert run["status"] == "waiting_approval"
    assert "rag_step" in run["outputs"]
    assert "analyze_step" in run["outputs"]

    # Approve and resume -> completes
    resumed = compiler.resume_workflow_run(run["task_id"], decision="approved", reviewer="lead")
    assert resumed["status"] == "completed"
    assert resumed["node_statuses"].get("end") == "completed"
