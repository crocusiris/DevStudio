import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.container import get_container, reset_container
from app.config import reset_settings_cache
from app.main import create_app
from app.persistence.db import Database


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("DEVSTUDIO_PGVECTOR_DSN", "")
    monkeypatch.setenv("DEVSTUDIO_RAG_RERANKER", "none")
    reset_settings_cache()
    db = Database(tmp_path / "history.db")
    reset_container(db=db)
    tasks = []
    approvals = []
    for i in range(1, 11):
        # Task 01 is newest. The others share a timestamp to exercise ID tie breaks.
        created = "2026-03-02" if i == 1 else "2026-03-01"
        task_id = f"tsk_{i:02}"
        title = {7: "Build 100%_done", 10: "Owner's audit"}.get(i, f"Build {i}")
        tasks.append((
            task_id, "other" if i == 9 else "main", "review" if i == 8 else "onboarding",
            title, "Lin" if i == 7 else "developer", "completed" if i == 7 else "waiting_approval",
            created, created,
        ))
        approvals.append((f"a_{i:02}", task_id, "approved" if i == 7 else "pending", created))
    db.executemany(
        """INSERT INTO harness_tasks
           (id, project_id, workflow_type, title, actor, status, created_at, updated_at, input_json)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, '{"key":"original"}')""",
        tasks,
    )
    db.executemany(
        """INSERT INTO harness_approvals
           (id, task_id, status, created_at, node_name, reason, requested_payload_json)
           VALUES (?, ?, ?, ?, 'review', 'Check', '{"payload":true}')""",
        approvals,
    )
    with TestClient(create_app()) as api:
        yield api
    reset_settings_cache()


def test_page_limits_and_offset(client: TestClient) -> None:
    page = client.get("/api/tasks/page").json()
    assert (page["offset"], page["limit"], page["total"]) == (0, 20, 10)
    assert len(page["items"]) == 10
    for params in ({"limit": 0}, {"limit": 101}, {"offset": -1}):
        assert client.get("/api/tasks/page", params=params).status_code == 422
    last = client.get("/api/tasks/page", params={"limit": 3, "offset": 10**20}).json()
    assert last["offset"] == 9
    assert [item["id"] for item in last["items"]] == ["tsk_02"]
    empty = client.get("/api/tasks/page?project_id=missing&limit=100&offset=100").json()
    assert empty == {"items": [], "offset": 0, "limit": 100, "total": 0, "pending_count": 0, "pending": []}


def test_anchor_and_pending_respect_filters(client: TestClient) -> None:
    filters = {"project_id": "main", "workflow_type": "onboarding", "q": "  buILD  ", "limit": 2}
    waiting = {**filters, "status": "waiting_approval"}
    page = client.get("/api/tasks/page", params={**waiting, "anchor_id": "tsk_03"}).json()
    assert (page["total"], page["offset"]) == (6, 4)
    assert [item["id"] for item in page["items"]] == ["tsk_03", "tsk_02"]
    for anchor in ("missing", "tsk_07", "tsk_08", "tsk_09", "tsk_10"):
        page = client.get("/api/tasks/page", params={**waiting, "anchor_id": anchor, "offset": 2}).json()
        assert page["offset"] == 2
        assert [item["id"] for item in page["items"]] == ["tsk_05", "tsk_04"]
    page = client.get("/api/tasks/page", params={**filters, "status": "completed"}).json()
    assert [item["id"] for item in page["items"]] == ["tsk_07"]
    assert page["pending_count"] == 6
    assert [a["id"] for a in page["pending"]] == ["a_01", "a_06", "a_05", "a_04"]
    assert page["pending"][0] == {
        "id": "a_01", "task_id": "tsk_01", "node_name": "review", "reason": "Check",
        "title": "Build 1", "project_id": "main",
    }


def test_literal_search(client: TestClient) -> None:
    cases = [
        ("lin", "tsk_07"), ("TSK_09", "tsk_09"), ("%_", "tsk_07"),
        ("OWNER'S", "tsk_10"), ("' OR 1=1 --", None),
    ]
    for q, task_id in cases:
        page = client.get("/api/tasks/page", params={"q": q}).json()
        assert [t["id"] for t in page["items"]] == ([task_id] if task_id else [])
    assert client.get("/api/tasks/page", params={"q": "  "}).json()["total"] == 10


def test_explicit_empty_project_selects_workspace_only(client: TestClient) -> None:
    db = get_container().db
    db.executemany(
        "UPDATE harness_tasks SET project_id = ? WHERE id = ?",
        [(None, "tsk_01"), ("", "tsk_04")],
    )
    assert len(client.get("/api/tasks").json()) == 10
    assert client.get("/api/tasks/page").json()["total"] == 10
    workspace = client.get("/api/tasks?project_id=&summary=true").json()
    assert [task["id"] for task in workspace] == ["tsk_01", "tsk_04"]
    page = client.get("/api/tasks/page?project_id=").json()
    assert page["items"] == workspace
    assert page["total"] == page["pending_count"] == 2
    assert [approval["task_id"] for approval in page["pending"]] == ["tsk_01", "tsk_04"]


def test_project_list_and_legacy_detail(client: TestClient) -> None:
    params = {"project_id": "main", "limit": 6}
    recent = client.get("/api/tasks", params={**params, "summary": True}).json()
    assert len(recent) == 6
    assert all(task["project_id"] == "main" for task in recent)
    assert recent == client.get("/api/tasks/page", params=params).json()["items"]
    assert all(recent[0][k] == {} for k in ("input", "context", "state", "checkpoint"))
    assert client.get("/api/tasks").json()[0]["input"] == {"key": "original"}
    assert client.get("/api/tasks/tsk_01").json()["input"] == {"key": "original"}
    assert client.get("/api/approvals?task_id=tsk_01").json()[0]["requested_payload"] == {"payload": True}


def test_page_does_not_read_task_or_approval_payloads(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    db = get_container().db
    connect = db._connect

    def authorize(action, table, column, *_):
        if action == sqlite3.SQLITE_READ and table in ("harness_tasks", "harness_approvals") and column.endswith("_json"):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    def guarded_connect():
        connection = connect()
        connection.set_authorizer(authorize)
        return connection

    monkeypatch.setattr(db, "_connect", guarded_connect)
    page = client.get("/api/tasks/page?anchor_id=tsk_05").json()
    assert page["total"] == 10 and page["pending_count"] == 9
