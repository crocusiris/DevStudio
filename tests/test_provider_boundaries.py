from __future__ import annotations

import subprocess
from pathlib import Path

import httpx
import pytest

from app.config import get_settings
from app.persistence.db import Database
from app.providers.mcp import McpService
from app.providers.rag import embed_text, local_hash_embedding
from app.skills.sandbox import SkillSandboxError, SkillSandboxRunner


def test_embedding_must_match_configured_dimensions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "embedding_api_key", "fixture")
    response = httpx.Response(200, request=httpx.Request("POST", "http://localhost/"),
                              json={"data": [{"embedding": [0.1, 0.2]}]})
    monkeypatch.setattr(httpx.Client, "post", lambda *args, **kwargs: response)
    assert embed_text("test", 3) == local_hash_embedding("test", 3)
    assert embed_text("test", 2) == [0.1, 0.2]


def test_http_discovery_does_not_mask_rpc_errors_with_cached_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    service = McpService(Database(tmp_path / "mcp.db"))
    server = service.register_server("fixture", transport="http", url="http://localhost/")
    reply = {"id": 2, "result": {"tools": [{"name": "echo"}]}}
    monkeypatch.setattr(service, "_http_rpc", lambda *_: reply)
    assert service.discover_tools(server["id"])[0]["tool_name"] == "echo"
    reply = {"id": 2, "error": {"code": -32603}}
    with pytest.raises(RuntimeError, match="tools/list"):
        service.discover_tools(server["id"])


def test_timeout_removes_only_the_named_container_and_checks_exit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "run.py").touch()
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        if command[1] == "run":
            raise subprocess.TimeoutExpired(command, 1)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(SkillSandboxError, match="timed out"):
        SkillSandboxRunner().execute_code_skill({"package_path": str(tmp_path), "entrypoint": "run.py"}, {}, "docker")
    name = calls[0][calls[0].index("--name") + 1]
    assert name.startswith("devstudio-skill-")
    assert calls[1] == ["docker", "container", "rm", "--force", name]
    assert calls[2][-1] == f"name=^/{name}$"
