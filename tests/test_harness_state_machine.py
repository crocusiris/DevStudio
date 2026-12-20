from __future__ import annotations

import json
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
    monkeypatch.setenv("DEV_AGENT_LLM_API_KEY", "")
    monkeypatch.setenv("DEV_AGENT_EMBEDDING_API_KEY", "")
    monkeypatch.setenv("DEV_AGENT_PGVECTOR_DSN", "")
    monkeypatch.setenv("DEV_AGENT_RAG_RERANKER", "none")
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
