from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from threading import BoundedSemaphore, Event

import pytest
from fastapi.testclient import TestClient

from app.api import projects_tasks
from app.api.container import get_container, reset_container
from app.config import reset_settings_cache
from app.main import create_app
from app.persistence.db import Database


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("DEVSTUDIO_PGVECTOR_DSN", "")
    monkeypatch.setenv("DEVSTUDIO_RAG_RERANKER", "none")
    reset_settings_cache()
    reset_container(db=Database(tmp_path / "live.db"))
    with TestClient(create_app()) as api:
        yield api
    reset_settings_cache()


def test_background_task_holds_lock_and_resumes_after_approval(client, tmp_path, monkeypatch):
    c = get_container()
    slots = BoundedSemaphore(1)
    monkeypatch.setattr(projects_tasks, "_background_slots", slots)
    entered, release = Event(), Event()
    plan = c.orchestrator.planner.plan

    def slow_plan(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return plan(*args, **kwargs)

    monkeypatch.setattr(c.orchestrator.planner, "plan", slow_plan)
    payload = {"workflow_type": "onboarding", "repo_path": str(tmp_path), "require_approval": True}
    try:
        response = client.post("/api/tasks?background=true", json=payload)
        assert response.status_code == 202
        initial = response.json()
        assert initial["status"] == "running" and initial["events"][0]["event_type"] == "task_started"
        assert entered.wait(5)
        url = f"/api/tasks/{initial['id']}"
        c.harness.recover_interrupted()
        assert client.get(url).json()["status"] == "running"
        busy = client.post("/api/tasks?background=true", json=payload)
        assert busy.status_code == 503 and busy.headers["Retry-After"]
        assert len(c.harness.list_tasks()) == 1
    finally:
        release.set()
    assert slots.acquire(timeout=10)
    slots.release()

    stream = client.get(url + "/events/stream")
    assert stream.headers["X-Accel-Buffering"] == "no"
    assert stream.text.endswith('event: status\ndata: {"status": "waiting_approval"}\n\n')
    waiting = client.get(url).json()
    cursor = waiting["events"][-1]["seq"]
    assert f"id: {cursor}\n" in stream.text
    decision = {"decision": "approved", "approval_id": waiting["approvals"][0]["id"]}
    finished = client.post(url + "/approval", json=decision).json()
    assert finished["status"] == "completed" and finished["artifacts"]

    replay = client.get(url + "/events/stream", headers={"Last-Event-ID": str(cursor)})
    data = [json.loads(line[6:]) for line in replay.text.splitlines() if line.startswith("data: ")]
    assert data[:-1] == [event for event in finished["events"] if event["seq"] > cursor]
    assert data[-2]["event_type"] == "task_completed"
    assert data[-1] == {"status": "completed"}


def test_background_errors_before_and_after_acceptance(client, tmp_path, monkeypatch):
    c = get_container()
    payload = {"workflow_type": "onboarding", "repo_path": str(tmp_path)}
    assert client.post("/api/tasks?background=true", json={**payload, "project_id": "missing"}).status_code == 400

    def fail(*args, **kwargs):
        raise RuntimeError("test failure")

    with monkeypatch.context() as patch:
        patch.setattr(c.harness, "create_task", fail)
        with pytest.raises(RuntimeError, match="test failure"):
            client.post("/api/tasks?background=true", json=payload)
    assert not c.harness.list_tasks()

    monkeypatch.setattr(c.orchestrator.planner, "plan", fail)
    accepted = client.post("/api/tasks?background=true", json=payload)
    assert accepted.status_code == 202
    url = f"/api/tasks/{accepted.json()['id']}"
    data = client.get(url + "/events/stream").text
    assert '"event_type": "task_failed"' in data
    assert data.endswith('event: status\ndata: {"status": "failed"}\n\n')
    assert client.get(url).json()["error"] == "test failure"


async def test_stream_publishes_before_completion_and_survives_idle(client, monkeypatch):
    harness = get_container().harness
    task, _ = harness.create_task(workflow_type="onboarding", title="Live")
    tid = task["id"]
    monkeypatch.setattr(projects_tasks, "_SSE_KEEPALIVE_SECONDS", 0.01)
    chunks = projects_tasks.stream_task_events(tid).body_iterator
    async with asyncio.timeout(5):
        assert (await anext(chunks)).startswith("id: 1\ndata: ")
        assert (await anext(chunks)) == ": keepalive\n\n"
        harness.complete_task(tid, {})
        assert (await anext(chunks)).startswith("id: 2\ndata: ")
        assert (await anext(chunks)) == 'event: status\ndata: {"status": "completed"}\n\n'
        with pytest.raises(StopAsyncIteration):
            await anext(chunks)
    url = f"/api/tasks/{tid}/events/stream"
    assert client.get(url, headers={"Last-Event-ID": "2"}).text.startswith("event: status\n")
    assert client.get(url, headers={"Last-Event-ID": "-1"}).status_code == 422
    assert client.get("/api/tasks/missing/events/stream").status_code == 404
