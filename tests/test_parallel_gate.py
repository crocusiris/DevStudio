"""Parallel workflow gates resume the exact same batch across processes."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import Mock

import pytest

from app.graphs.workflow_compiler import WorkflowCompilerService
from app.persistence.db import Database, to_json


def service(path: Path, skills: Mock) -> WorkflowCompilerService:
    return WorkflowCompilerService(db=Database(path), skill_registry=skills)


def node(name: str, kind: str) -> dict:
    config = {"skill_code": name} if kind == "skill" else {}
    return {"id": name, "type": kind, "config": config}


def edges(*pairs: tuple[str, str]) -> list[dict]:
    return [{"id": f"{a}_{b}", "source": a, "target": b} for a, b in pairs]


def pending(run: dict, node_id: str) -> str:
    assert run["status"] == run["task"]["status"] == "waiting_approval"
    assert run["node_statuses"][node_id] == "waiting_approval"
    assert run["task"]["pending_node"] == node_id
    requests = [a for a in run["task"]["approvals"] if a["status"] == "pending"]
    assert len(requests) == 1 and requests[0]["node_name"] == node_id
    return requests[0]["id"]


def test_parallel_gate_preserves_sibling_and_join_across_restart(tmp_path):
    path = tmp_path / "gates.db"
    skills = Mock()
    skills.invoke_skill.side_effect = [{"ticket": "Q-17"}, {"log": "once"}]
    compiler = service(path, skills)
    definition = {
        "nodes": [
            node("start", "start"), node("before", "skill"), node("fork", "parallel"),
            node("gate", "human_approval"),
            {**node("peer", "skill"), "input_mapping": {"id": "{{before.ticket}}"}},
            {**node("join", "end"), "input_mapping": {"ok": "{{gate.approved}}", "log": "{{peer.log}}"}},
        ],
        "edges": edges(("start", "before"), ("before", "fork"), ("fork", "peer"),
                       ("fork", "gate"), ("peer", "join"), ("gate", "join")),
    }
    workflow = compiler.create_workflow("Parallel gate", "", definition)
    run = compiler.execute_workflow(workflow["id"])
    approval_id = pending(run, "gate")
    assert set(run["task"]["checkpoint"]["next_nodes"]) == {"gate", "peer"}
    assert skills.invoke_skill.call_count == 1

    compiler.delete_workflow(workflow["id"])
    resumed = service(path, skills).resume_workflow_run(run["task_id"], "approved", approval_id=approval_id)
    assert resumed["status"] == "completed"
    assert resumed["io_traces"]["join"]["resolved_inputs"] == {"ok": True, "log": "once"}
    assert [call.kwargs["skill_code"] for call in skills.invoke_skill.call_args_list] == ["before", "peer"]
    assert skills.invoke_skill.call_args.kwargs["inputs"] == {"id": "Q-17"}
    assert skills.invoke_skill.call_args.kwargs["agent_code"] == "workflow_runner"
    assert len(resumed["task"]["artifacts"]) == 1


@pytest.mark.parametrize("decision", ["approved", "rejected"])
def test_distinct_parallel_gates_require_separate_decisions(tmp_path, decision):
    path = tmp_path / "gates.db"
    skills = Mock()
    skills.invoke_skill.return_value = {"done": True}
    compiler = service(path, skills)
    definition = {
        "nodes": [node("start", "start"), node("a", "human_approval"), node("b", "human_approval"),
                  node("peer", "skill"), node("join", "end")],
        "edges": edges(("start", "a"), ("start", "b"), ("start", "peer"),
                       ("a", "join"), ("b", "join"), ("peer", "join")),
    }
    workflow = compiler.create_workflow("Two approvals", "", definition)
    run = compiler.execute_workflow(workflow["id"])
    first_id = pending(run, "a")
    tid = run["task_id"]
    second = service(path, skills).resume_workflow_run(tid, "approved", approval_id=first_id)
    second_id = pending(second, "b")
    assert first_id != second_id
    assert second["node_statuses"]["a"] == "approved"
    assert "join" not in second["outputs"]
    with pytest.raises(ValueError, match="No pending approval"):
        compiler.resume_workflow_run(tid, "approved", approval_id=first_id)
    assert pending(compiler.get_run(run["id"]), "b") == second_id
    skills.invoke_skill.assert_not_called()

    result = service(path, skills).resume_workflow_run(tid, decision, approval_id=second_id)
    assert len(result["task"]["approvals"]) == 2
    assert all(a["status"] != "pending" for a in result["task"]["approvals"])
    if decision == "rejected":
        assert result["status"] == "rejected"
        assert not result["task"]["artifacts"]
        skills.invoke_skill.assert_not_called()
    else:
        assert result["status"] == "completed"
        assert set(result["outputs"]["join"]["summary_keys"]) == {"start", "a", "b", "peer"}
        skills.invoke_skill.assert_called_once()
        assert len(result["task"]["artifacts"]) == 1


def test_legacy_gate_checkpoint_resumes_at_gate_not_at_successor(tmp_path):
    skills = Mock()
    compiler = service(tmp_path / "legacy.db", skills)
    wf = compiler.create_workflow("Legacy", "", {
        "nodes": [node("start", "start"), node("gate", "human_approval"), node("end", "end")],
        "edges": edges(("start", "gate"), ("gate", "end")),
    })
    run = compiler.execute_workflow(wf["id"])
    checkpoint = run["task"]["checkpoint"]
    checkpoint["state"].pop("resume_nodes")
    checkpoint["next_nodes"] = ["end"]
    compiler.db.execute("UPDATE harness_tasks SET checkpoint_json = ? WHERE id = ?",
                        (to_json(checkpoint), run["task_id"]))
    result = compiler.resume_workflow_run(run["task_id"], "approved", approval_id=pending(run, "gate"))
    assert result["status"] == "completed"
    assert result["outputs"]["gate"]["approved"] is True
    assert "gate" in result["outputs"]["end"]["summary_keys"]


def test_conditional_route_skips_unselected_gate(tmp_path):
    compiler = service(tmp_path / "branch.db", Mock())
    wf = compiler.create_workflow("Conditional gate", "", {
        "nodes": [node("start", "start"), node("gate", "human_approval"), node("end", "end")],
        "edges": [
            {"id": "high", "source": "start", "target": "gate", "condition": "{{inputs.high}} == true"},
            {"id": "low", "source": "start", "target": "end", "condition": "else"},
            {"id": "signed", "source": "gate", "target": "end"},
        ],
    })
    result = compiler.execute_workflow(wf["id"], inputs={"high": False})
    assert result["status"] == "completed"
    assert result["taken_edges"] == ["low"]
    assert not result["task"]["approvals"]


def test_invalid_batch_is_rejected_before_recording_a_decision(tmp_path):
    skills = Mock()
    skills.invoke_skill.return_value = {"done": True}
    compiler = service(tmp_path / "invalid.db", skills)
    wf = compiler.create_workflow("Do not replay", "", {
        "nodes": [node("start", "start"), node("before", "skill"), node("gate", "human_approval")],
        "edges": edges(("start", "before"), ("before", "gate")),
    })
    run = compiler.execute_workflow(wf["id"])
    approval_id = pending(run, "gate")
    checkpoint = run["task"]["checkpoint"]
    checkpoint["state"]["resume_nodes"] = checkpoint["next_nodes"] = ["before", "gate"]
    compiler.db.execute("UPDATE harness_tasks SET checkpoint_json = ? WHERE id = ?",
                        (to_json(checkpoint), run["task_id"]))
    with pytest.raises(ValueError, match="Invalid pending workflow nodes"):
        compiler.resume_workflow_run(run["task_id"], "approved", approval_id=approval_id)
    assert pending(compiler.get_run(run["id"]), "gate") == approval_id
    skills.invoke_skill.assert_called_once()
