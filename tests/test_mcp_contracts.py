from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.container import reset_container
from app.config import reset_settings_cache
from app.main import create_app
from app.persistence.db import Database
from scripts.mcp_demo_server import handle_request


ROOT = Path(__file__).resolve().parent.parent
SERVER_SCRIPT = ROOT / "scripts" / "mcp_demo_server.py"
TOOL_NAMES = {"repo_tree_summary", "git_recent_commits", "dependency_risk_check"}


def _request(request_id: int, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}}


def test_initialize_and_tools_list_json_rpc_contract() -> None:
    initialized = handle_request(_request(1, "initialize"))
    assert initialized["jsonrpc"] == "2.0"
    assert initialized["id"] == 1
    assert initialized["result"]["protocolVersion"] == "2024-11-05"
    assert initialized["result"]["serverInfo"] == {"name": "devstudio-local-mcp", "version": "1.0.0"}
    assert "tools" in initialized["result"]["capabilities"]

    listed = handle_request(_request(2, "tools/list"))
    tools = {tool["name"]: tool for tool in listed["result"]["tools"]}
    assert set(tools) == TOOL_NAMES
    for name, tool in tools.items():
        assert tool["description"]
        assert tool["inputSchema"]["type"] == "object"
        assert tool["inputSchema"]["required"] == ["path"], name
        assert "path" in tool["inputSchema"]["properties"]


@pytest.mark.parametrize(
    ("tool_name", "arguments", "expected_key"),
    [
        ("repo_tree_summary", {"max_depth": 1}, "directories"),
        ("git_recent_commits", {"limit": 2}, "commits"),
        ("dependency_risk_check", {}, "manifests"),
    ],
)
def test_every_tool_call_returns_structured_json(
    tmp_path: Path,
    tool_name: str,
    arguments: dict[str, Any],
    expected_key: str,
) -> None:
    response = handle_request(
        _request(7, "tools/call", {"name": tool_name, "arguments": {"path": str(tmp_path), **arguments}})
    )

    assert "error" not in response
    result = response["result"]
    assert expected_key in result["structured"]
    assert result["content"][0]["type"] == "text"
    assert json.loads(result["content"][0]["text"]) == result["structured"]


def test_unknown_method_and_tool_use_json_rpc_error_codes() -> None:
    unknown_method = handle_request(_request(10, "resources/list"))
    assert unknown_method["error"]["code"] == -32601
    assert unknown_method["id"] == 10

    unknown_tool = handle_request(_request(11, "tools/call", {"name": "not_a_tool", "arguments": {}}))
    assert unknown_tool["error"]["code"] == -32000
    assert "Unknown MCP tool" in unknown_tool["error"]["message"]


def test_real_stdio_subprocess_preserves_json_rpc_contract(tmp_path: Path) -> None:
    messages = [
        _request(1, "initialize"),
        _request(2, "tools/list"),
        _request(3, "tools/call", {"name": "repo_tree_summary", "arguments": {"path": str(tmp_path)}}),
        _request(4, "not/a-method"),
    ]
    process = subprocess.run(
        [sys.executable, str(SERVER_SCRIPT)],
        input="\n".join(json.dumps(message) for message in messages) + "\n",
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )

    assert process.returncode == 0, process.stderr
    responses = [json.loads(line) for line in process.stdout.splitlines() if line.strip()]
    by_id = {response["id"]: response for response in responses}
    assert set(by_id) == {1, 2, 3, 4}
    assert by_id[1]["result"]["protocolVersion"]
    assert {tool["name"] for tool in by_id[2]["result"]["tools"]} == TOOL_NAMES
    assert by_id[3]["result"]["structured"]["path"] == str(tmp_path.resolve())
    assert by_id[4]["error"]["code"] == -32601


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("DEV_AGENT_LLM_API_KEY", "")
    monkeypatch.setenv("DEV_AGENT_EMBEDDING_API_KEY", "")
    monkeypatch.setenv("DEV_AGENT_PGVECTOR_DSN", "")
    monkeypatch.setenv("DEV_AGENT_RAG_RERANKER", "none")
    reset_settings_cache()
    reset_container(db=Database(tmp_path / "mcp-contracts.db"))
    yield TestClient(create_app())
    reset_settings_cache()


def test_mcp_governance_api_blocks_disabled_and_unapproved_tools_and_logs_success(
    client: TestClient,
    tmp_path: Path,
) -> None:
    registered = client.post(
        "/api/mcp/servers",
        json={
            "name": "contract-test-mcp",
            "transport": "stdio",
            "command": sys.executable,
            "args": [str(SERVER_SCRIPT)],
            "description": "Integration governance server",
        },
    )
    assert registered.status_code == 200
    server = registered.json()

    discovered = client.post(f"/api/mcp/servers/{server['id']}/discover")
    assert discovered.status_code == 200
    assert {tool["tool_name"] for tool in discovered.json()} == TOOL_NAMES
    tool = next(tool for tool in discovered.json() if tool["tool_name"] == "repo_tree_summary")
    assert tool["approval_status"] == "pending"

    def invoke() -> Any:
        return client.post(
            f"/api/mcp/servers/{server['id']}/tools/repo_tree_summary/invoke",
            json={"arguments": {"path": str(tmp_path), "max_depth": 1}, "agent_code": "contract-test"},
        )

    pending = invoke()
    assert pending.status_code == 403
    assert "pending" in pending.json()["detail"]

    rejected = client.post(
        f"/api/mcp/tools/{tool['id']}/approve",
        json={"approval_status": "rejected", "approved_by": "security-admin"},
    )
    assert rejected.status_code == 200
    rejected_call = invoke()
    assert rejected_call.status_code == 403
    assert "rejected" in rejected_call.json()["detail"]

    approved = client.post(
        f"/api/mcp/tools/{tool['id']}/approve",
        json={"approval_status": "approved", "approved_by": "security-admin"},
    )
    assert approved.status_code == 200

    assert client.patch(f"/api/mcp/servers/{server['id']}/toggle", params={"enabled": False}).status_code == 200
    disabled_server = invoke()
    assert disabled_server.status_code == 403
    assert "server" in disabled_server.json()["detail"].lower()
    assert "disabled" in disabled_server.json()["detail"]
    assert client.patch(f"/api/mcp/servers/{server['id']}/toggle", params={"enabled": True}).status_code == 200

    assert client.patch(f"/api/mcp/tools/{tool['id']}/toggle", params={"enabled": False}).status_code == 200
    disabled_tool = invoke()
    assert disabled_tool.status_code == 403
    assert "tool" in disabled_tool.json()["detail"].lower()
    assert "disabled" in disabled_tool.json()["detail"]
    assert client.patch(f"/api/mcp/tools/{tool['id']}/toggle", params={"enabled": True}).status_code == 200

    succeeded = invoke()
    assert succeeded.status_code == 200
    invocation = succeeded.json()
    assert invocation["status"] == "success"
    assert invocation["latency_ms"] >= 0
    assert invocation["result"]["structured"]["path"] == str(tmp_path.resolve())

    logs_response = client.get("/api/mcp/logs", params={"server_id": server["id"]})
    assert logs_response.status_code == 200
    logs = logs_response.json()
    assert len(logs) == 1
    assert logs[0]["id"] == invocation["log_id"]
    assert logs[0]["status"] == "success"
    assert logs[0]["latency_ms"] == invocation["latency_ms"]
    assert logs[0]["result"] == invocation["result"]
    assert logs[0]["agent_code"] == "contract-test"
