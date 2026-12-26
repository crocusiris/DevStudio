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
    monkeypatch.setenv("DEVSTUDIO_LLM_API_KEY", "")
    monkeypatch.setenv("DEVSTUDIO_EMBEDDING_API_KEY", "")
    monkeypatch.setenv("DEVSTUDIO_PGVECTOR_DSN", "")
    monkeypatch.setenv("DEVSTUDIO_RAG_RERANKER", "none")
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


def test_project_path_must_agree_and_custom_tasks_use_workflow_api(client: TestClient, tmp_path: Path) -> None:
    for key in ("name", "root_path"):
        payload = {"name": "example", "root_path": str(tmp_path), key: "  "}
        assert client.post("/api/projects", json=payload).status_code == 422

    project = client.post("/api/projects", json={"name": "sample", "root_path": str(tmp_path)}).json()
    body = {"workflow_type": "onboarding", "project_id": project["id"], "repo_path": str(tmp_path / "other")}
    assert client.post("/api/tasks", json=body).status_code == 400
    assert client.post("/api/tasks", json={**body, "project_id": "missing"}).status_code == 400
    assert client.post("/api/tasks", json={"workflow_type": "custom_workflow"}).status_code == 422
    assert get_container().resolve_repo_path(project["id"], str(tmp_path)) == str(tmp_path.resolve())


def test_api_fallback_and_rag_validation(client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dist = tmp_path / "web" / "dist"
    dist.mkdir(parents=True)
    (dist / "index.html").write_text("spa")
    monkeypatch.setattr(type(get_settings()), "resource_root", property(lambda _: tmp_path))
    with TestClient(create_app()) as frontend:
        assert frontend.get("/some/route").text == "spa"
        missing = frontend.get("/api/no-such-route")
        assert missing.status_code == 404 and missing.json()["detail"] == "Not Found"
    for limit in (0, -1):
        assert client.post("/api/rag/search", json={"query": "x", "top_k": limit}).status_code == 422
        assert client.post("/api/benchmarks/run", json={"suite": "rag", "top_k": limit}).status_code == 422
    doc = {"source_path": "token.txt", "content": "Literal <|endoftext|> text"}
    response = client.post("/api/rag/ingest", json={"documents": [doc]})
    assert response.json()["ingested"] == 1


def test_relocation_preserves_user_paths_and_grants(client: TestClient, tmp_path: Path) -> None:
    container = get_container()
    db = container.db
    custom = container.projects.create("User project", str(tmp_path / "mine"))
    db.execute("UPDATE projects SET root_path = 'old' WHERE id <> ?", (custom["id"],))
    db.execute("UPDATE mcp_servers SET args_json = ? WHERE name = 'devstudio-local-mcp'",
               ('["/old/scripts/mcp_demo_server.py"]',))
    db.execute("UPDATE marketplace_packages SET source_url = 'file:///old/plugin.json'")
    db.execute("UPDATE skills SET package_path = ?, enabled = 0 WHERE skill_code = 'code_complexity_audit'",
               ("/old/app/marketplace/builtin_packs/code_quality_scanner/skills/code_complexity_audit",))
    approvals = db.fetchall("SELECT * FROM skill_approvals")
    reset_container(db)
    projects = {p["id"]: p for p in client.get("/api/projects").json()}
    assert projects[custom["id"]]["root_path"] == custom["root_path"]
    assert all(p["root_path"] != "old" for p in projects.values())
    skill = get_container().skills.get_skill("code_complexity_audit")
    assert (Path(skill["package_path"]) / "run.py").is_file()
    assert not skill["enabled"] and approvals == db.fetchall("SELECT * FROM skill_approvals")
    server = client.get("/api/mcp/servers").json()[0]
    assert client.post(f"/api/mcp/servers/{server['id']}/discover").raise_for_status().json()
