from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.container import get_container, reset_container
from app.config import get_settings, reset_settings_cache
from app.main import create_app
from app.persistence.db import Database


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("DEV_AGENT_LLM_API_KEY", "")
    monkeypatch.setenv("DEV_AGENT_EMBEDDING_API_KEY", "")
    monkeypatch.setenv("DEV_AGENT_PGVECTOR_DSN", "")
    monkeypatch.setenv("DEV_AGENT_RAG_RERANKER", "none")
    reset_settings_cache()
    reset_container(db=Database(tmp_path / "scope.db"))
    yield TestClient(create_app())
    reset_settings_cache()


def test_empty_project_uses_current_workspace(client: TestClient, tmp_path: Path) -> None:
    other = tmp_path / "other-repo"
    other.mkdir()
    created = client.post("/api/projects", json={"name": "Other", "root_path": str(other)})
    assert created.status_code == 200

    response = client.post("/api/tasks", json={"workflow_type": "onboarding", "title": "Workspace default"})
    assert response.status_code == 200
    repo_path = response.json()["context"]["repo_path"]
    assert repo_path == str(Path(get_settings().project_root).resolve())
    assert repo_path != str(other.resolve())


def test_unknown_project_is_rejected(client: TestClient) -> None:
    response = client.post("/api/tasks", json={"workflow_type": "onboarding", "project_id": "prj_missing"})
    assert response.status_code == 400
    assert "not found" in response.json()["detail"]


def test_coach_uses_requested_memory_scope(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, str] = {}

    def fake_memories(scope_type: str, scope_id: str, query: str = "", top_k: int = 3):
        seen["scope_type"] = scope_type
        seen["scope_id"] = scope_id
        return [{"category": "rule", "content": "platform review must name an owner"}]

    monkeypatch.setattr(get_container().memory, "retrieve_active_memories", fake_memories)
    response = client.post(
        "/api/coach/chat",
        json={
            "question": "发布前要确认什么？",
            "memory_scope_type": "team",
            "memory_scope_id": "platform",
        },
    )
    assert response.status_code == 200
    assert seen == {"scope_type": "team", "scope_id": "platform"}
    assert any("platform review must name an owner" in item for item in response.json()["active_memories_used"])
