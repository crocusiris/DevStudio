from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.container import get_container, reset_container
from app.config import reset_settings_cache
from app.main import create_app
from app.persistence.db import Database


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("DEVSTUDIO_LLM_API_KEY", "")
    monkeypatch.setenv("DEVSTUDIO_EMBEDDING_API_KEY", "")
    monkeypatch.setenv("DEVSTUDIO_PGVECTOR_DSN", "")
    monkeypatch.setenv("DEVSTUDIO_RAG_RERANKER", "none")
    reset_settings_cache()
    reset_container(db=Database(tmp_path / "harness.db"))
    yield TestClient(create_app())
    reset_settings_cache()


def _start_pr_review(client: TestClient, repo_path: Path, **overrides: Any) -> dict[str, Any]:
    payload = {
        "workflow_type": "pr_review",
        "title": "Harness PR review",
        "repo_path": str(repo_path),
        "actor": "alice",
        "require_approval": True,
        "diff_text": "+++ b/sample.py\n+def greet(name):\n+    return name\n",
        **overrides,
    }
    response = client.post("/api/tasks", json=payload)
    assert response.status_code == 200
    return response.json()


def _event_types(task: dict[str, Any]) -> set[str]:
    return {event["event_type"] for event in task["events"]}


def _assert_retry_rejected(client: TestClient, task_id: str, **payload: str) -> None:
    harness = get_container().harness
    before = harness.get_task(task_id)
    assert before is not None

    response = client.post(f"/api/tasks/{task_id}/retry", json=payload)

    assert response.status_code == 400
    # Task detail includes the checkpoint, approvals, artifacts and event timeline.
    assert harness.get_task(task_id) == before


def test_waiting_approval_rejection_emits_events_without_report(
    client: TestClient,
    tmp_path: Path,
) -> None:
    waiting = _start_pr_review(client, tmp_path)
    assert waiting["status"] == "waiting_approval"
    assert waiting["pending_node"] == "approval_gate"

    response = client.post(
        f"/api/tasks/{waiting['id']}/approval",
        json={"decision": "rejected", "reviewer": "lead", "comment": "Changes required"},
    )

    assert response.status_code == 200
    rejected = response.json()
    assert rejected["status"] == "rejected"
    assert rejected["pending_node"] is None
    assert {"approval_rejected", "task_rejected"} <= _event_types(rejected)
    assert rejected["artifacts"] == []
    assert get_container().harness.artifacts.list_by_task(waiting["id"]) == []


def test_approval_completion_has_monotonic_events_and_project_artifacts(
    client: TestClient,
    tmp_path: Path,
) -> None:
    project_response = client.post(
        "/api/projects",
        json={"name": "Harness project", "root_path": str(tmp_path), "description": "Artifact ownership"},
    )
    assert project_response.status_code == 200
    project_id = project_response.json()["id"]
    waiting = _start_pr_review(client, tmp_path, project_id=project_id)

    response = client.post(
        f"/api/tasks/{waiting['id']}/approval",
        json={"decision": "approved", "reviewer": "lead", "comment": "LGTM"},
    )

    assert response.status_code == 200
    completed = response.json()
    assert completed["status"] == "completed"
    sequences = [event["seq"] for event in completed["events"]]
    assert sequences == list(range(1, len(sequences) + 1))
    assert {
        "checkpoint_saved",
        "approval_granted",
        "task_resumed",
        "artifact_created",
        "task_completed",
    } <= _event_types(completed)

    by_task = get_container().harness.artifacts.list_by_task(waiting["id"])
    by_project = get_container().harness.artifacts.list_by_project(project_id)
    assert len(by_task) == 1
    assert [artifact["id"] for artifact in by_project] == [by_task[0]["id"]]
    assert by_task[0]["project_id"] == project_id
    assert by_task[0]["artifact_type"] == "pr_review_report"


@pytest.mark.parametrize("payload", [{}, {"node_name": "reporter"}], ids=["default", "reporter"])
def test_retry_cannot_bypass_pending_approval(
    client: TestClient,
    tmp_path: Path,
    payload: dict[str, str],
) -> None:
    waiting = _start_pr_review(client, tmp_path)
    assert waiting["status"] == "waiting_approval"
    assert any(approval["status"] == "pending" for approval in waiting["approvals"])

    _assert_retry_rejected(client, waiting["id"], **payload)


def test_retry_cannot_publish_rejected_review(client: TestClient, tmp_path: Path) -> None:
    waiting = _start_pr_review(client, tmp_path)
    rejected = client.post(
        f"/api/tasks/{waiting['id']}/approval",
        json={"decision": "rejected", "reviewer": "lead"},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"

    _assert_retry_rejected(client, waiting["id"], node_name="reporter")


@pytest.mark.parametrize("node_name", ["unknown_node", "approval_gate", "onboarding"])
def test_retry_rejects_invalid_pr_review_node(client: TestClient, tmp_path: Path, node_name: str) -> None:
    completed = _start_pr_review(client, tmp_path, require_approval=False)
    assert completed["status"] == "completed"

    _assert_retry_rejected(client, completed["id"], node_name=node_name)


def test_retry_rejects_custom_workflow_task(client: TestClient, tmp_path: Path) -> None:
    workflows = get_container().workflows
    definition = {
        "nodes": [{"id": "start", "type": "start"}, {"id": "end", "type": "end"}],
        "edges": [{"id": "e1", "source": "start", "target": "end"}],
    }
    workflow = workflows.create_workflow("Custom retry", "Minimal DAG", definition)
    run = workflows.execute_workflow(workflow["id"], repo_path=str(tmp_path))
    assert run["status"] == "completed"

    _assert_retry_rejected(client, run["task_id"], node_name="reporter")


def test_reporter_retry_preserves_approval(client: TestClient, tmp_path: Path) -> None:
    waiting = _start_pr_review(client, tmp_path)
    approval = client.post(
        f"/api/tasks/{waiting['id']}/approval",
        json={"decision": "approved", "reviewer": "lead-bob", "comment": "Ready to ship"},
    )
    assert approval.status_code == 200
    completed = approval.json()
    assert completed["status"] == "completed"

    response = client.post(f"/api/tasks/{completed['id']}/retry", json={"node_name": "reporter"})

    assert response.status_code == 200
    retried = response.json()
    assert retried["status"] == "completed"
    assert retried["pending_node"] is None
    assert retried["approvals"] == completed["approvals"]
    assert retried["state"].get("approval_status") == "approved"
    assert retried["state"]["approval_reviewer"] == "lead-bob"
    assert retried["state"]["approval_comment"] == "Ready to ship"
    assert "lead-bob" in retried["state"]["report"]["markdown"]
    new_events = retried["events"][len(completed["events"]):]
    assert any(e["event_type"] == "node_completed" and e["node_name"] == "reporter" for e in new_events)


def test_retry_resumes_failed_reviewer_from_last_checkpoint(
    client: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_review(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("Reviewer unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(get_container().orchestrator.reviewer, "review", fail_review)
        failed = _start_pr_review(client, tmp_path, require_approval=False)

    assert failed["status"] == "failed"
    assert "Reviewer unavailable" in failed["error"]
    assert failed["pending_node"] == "reviewer"
    assert any(e["event_type"] == "task_failed" and e["node_name"] == "reviewer" for e in failed["events"])
    analysis = failed["checkpoint"]["state"]["analysis"]

    response = client.post(f"/api/tasks/{failed['id']}/retry", json={})

    assert response.status_code == 200
    recovered = response.json()
    assert recovered["status"] == "completed"
    assert recovered["error"] is None
    assert recovered["pending_node"] is None
    assert recovered["state"]["analysis"] == analysis
    assert recovered["state"]["review"]
    assert recovered["artifacts"]
    new_events = recovered["events"][len(failed["events"]):]
    entered = [e["node_name"] for e in new_events if e["event_type"] == "node_entered"]
    assert entered[0] == "reviewer"
    assert not {"planner", "analyzer"}.intersection(entered)


def test_failed_task_retries_from_checkpoint_to_completion(
    client: TestClient,
    tmp_path: Path,
) -> None:
    response = client.post(
        "/api/tasks",
        json={
            "workflow_type": "onboarding",
            "title": "Retry recovery",
            "repo_path": str(tmp_path),
            "require_approval": False,
        },
    )
    assert response.status_code == 200
    task = response.json()
    assert task["status"] == "completed"

    harness = get_container().harness
    harness.fail_task(task["id"], task["state"], error="Injected reporter failure", node_name="reporter")
    failed = client.get(f"/api/tasks/{task['id']}")
    assert failed.status_code == 200
    assert failed.json()["status"] == "failed"
    assert failed.json()["error"] == "Injected reporter failure"

    retry = client.post(
        f"/api/tasks/{task['id']}/retry",
        json={"node_name": "reporter", "actor": "recovery-bot"},
    )

    assert retry.status_code == 200
    recovered = retry.json()
    assert recovered["status"] == "completed"
    assert recovered["error"] is None
    assert "node_retried" in _event_types(recovered)
    assert recovered["events"][-1]["event_type"] == "task_completed"


def test_critical_pr_finding_auto_gates_without_explicit_approval_flag(
    client: TestClient,
    tmp_path: Path,
) -> None:
    task = _start_pr_review(
        client,
        tmp_path,
        require_approval=False,
        diff_text="+++ b/settings.py\n+api_key = 'sk-supersecret123456'\n",
    )

    assert task["status"] == "waiting_approval"
    assert task["state"]["supervision"]["requires_approval"] is True
    decision = task["state"]["supervision"]["policy_decision"]
    assert decision["requires_approval"] is True
    assert any("Critical PR change risk" in reason for reason in decision["reasons"])


def test_sse_timeline_serializes_harness_events_and_terminal_status(
    client: TestClient,
    tmp_path: Path,
) -> None:
    response = client.post(
        "/api/tasks",
        json={
            "workflow_type": "onboarding",
            "title": "SSE timeline",
            "repo_path": str(tmp_path),
            "require_approval": False,
        },
    )
    task = response.json()

    with client.stream("GET", f"/api/tasks/{task['id']}/events/stream") as stream:
        assert stream.status_code == 200
        assert stream.headers["content-type"].startswith("text/event-stream")
        body = "".join(stream.iter_text())

    streamed_events = [
        json.loads(line.removeprefix("data: "))
        for line in body.splitlines()
        if line.startswith("data: ") and '"task_id"' in line
    ]
    assert streamed_events == get_container().harness.events.list_events(task["id"])
    assert "event: status\n" in body
    assert 'data: {"status": "completed"}' in body


def test_task_api_error_contracts_for_missing_task_and_missing_approval(
    client: TestClient,
    tmp_path: Path,
) -> None:
    missing = client.get("/api/tasks/not-a-task")
    assert missing.status_code == 404
    assert missing.json()["detail"] == "Task not found"

    missing_approval = client.post(
        "/api/tasks/not-a-task/approval",
        json={"decision": "approved", "reviewer": "lead"},
    )
    assert missing_approval.status_code == 404

    response = client.post(
        "/api/tasks",
        json={
            "workflow_type": "onboarding",
            "title": "No pending approval",
            "repo_path": str(tmp_path),
            "require_approval": False,
        },
    )
    task_id = response.json()["id"]
    no_pending = client.post(
        f"/api/tasks/{task_id}/approval",
        json={"decision": "approved", "reviewer": "lead"},
    )
    assert no_pending.status_code == 400
    assert "No pending approval" in no_pending.json()["detail"]


def test_worker_restart_recovers_only_unowned_tasks(client: TestClient, tmp_path: Path) -> None:
    service = get_container()
    harness = service.harness
    with harness.execution() as tid:
        harness.create_task("onboarding", "Resume me", repo_path=str(tmp_path), task_id=tid,
                            input_payload={"learning_goal": "recovery"})
        harness.events.append(tid, "node_entered", node_name="planner")
        from app.harness.runtime import HarnessRuntime

        other = HarnessRuntime(Database(harness.db.db_path))
        stale_lock = Path(other._execution_lock("legacy-completed-task").lock_file)
        stale_lock.touch()
        other.recover_interrupted()
        assert not stale_lock.exists()
        assert harness.get_task(tid)["status"] == "running"

    other.recover_interrupted()
    other.recover_interrupted()
    failed = harness.get_task(tid)
    assert failed["status"] == "failed" and failed["pending_node"] == "planner"
    assert len([e for e in failed["events"] if e["event_type"] == "task_failed"]) == 1
    retried = client.post(f"/api/tasks/{tid}/retry", json={}).raise_for_status().json()
    assert retried["status"] == "completed" and len(retried["artifacts"]) == 1
    assert retried["state"]["input_payload"]["learning_goal"] == "recovery"
    assert not Path(other._execution_lock(tid).lock_file).exists()


def test_failed_final_commit_leaves_no_partial_report(client: TestClient, tmp_path: Path) -> None:
    db = get_container().db
    db.execute(
        """CREATE TRIGGER fail_completion BEFORE INSERT ON harness_events
           WHEN NEW.event_type = 'task_completed'
           BEGIN SELECT RAISE(ABORT, 'completion unavailable'); END"""
    )
    failed = client.post("/api/tasks", json={"workflow_type": "onboarding", "repo_path": str(tmp_path)}).json()
    assert failed["status"] == "failed" and failed["artifacts"] == []
    assert "artifact_created" not in _event_types(failed)
    db.execute("DROP TRIGGER fail_completion")
    retried = client.post(f"/api/tasks/{failed['id']}/retry", json={}).json()
    assert retried["status"] == "completed" and len(retried["artifacts"]) == 1


def test_node_completion_event_and_checkpoint_are_atomic(client: TestClient, tmp_path: Path) -> None:
    harness = get_container().harness
    task, _ = harness.create_task("onboarding", "Atomic checkpoint", repo_path=str(tmp_path))
    before = harness.get_task(task["id"])
    harness.db.execute(
        """CREATE TRIGGER fail_node_checkpoint BEFORE INSERT ON harness_events
           WHEN NEW.event_type = 'checkpoint_saved'
           BEGIN SELECT RAISE(ABORT, 'checkpoint unavailable'); END"""
    )
    with pytest.raises(sqlite3.IntegrityError):
        harness.record_node_completion(task["id"], "planner", {"completed_nodes": ["planner"]}, {"steps": []})
    assert harness.get_task(task["id"]) == before
