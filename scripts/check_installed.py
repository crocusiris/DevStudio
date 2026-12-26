"""Run with python -I in a clean environment after installing a wheel or sdist."""

import os
import re
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient


def check_installation() -> None:
    from app.config import get_settings
    from app.main import app

    settings = get_settings()
    assert settings.resource_root.name == "_bundled", "Expected a non-editable installation"
    assert settings.project_root == Path.cwd()
    with TestClient(app) as client:
        assert Path("data/devstudio.db").is_file()
        assert client.get("/api/system/status").raise_for_status().json()["status"] == "ok"
        html = client.get("/").raise_for_status().text
        for extension, mime in (("js", "javascript"), ("css", "text/css")):
            path = re.search(rf'"/assets/[^"]+\.{extension}"', html)
            assert path, f"Missing {extension} in index.html"
            asset = client.get(path.group().strip('"')).raise_for_status()
            assert asset.content and mime in asset.headers["content-type"]

        catalog = client.get("/api/marketplace/catalog").raise_for_status().json()
        assert {pack["package_code"] for pack in catalog} >= {
            "code_quality_scanner", "governance_prompts", "local_repo_mcp",
            "rag_eval_benchmark", "security_gate_workflow", "security_standards_rag",
        }
        docs = client.get("/api/rag/documents?collection=governance_standards").raise_for_status().json()
        assert len(docs) == 2
        skill = client.post("/api/skills/code_complexity_audit/tests").raise_for_status().json()
        assert skill["passed"], skill
        gold = client.post("/api/rag/gold-sets/load-default").raise_for_status().json()
        assert gold["documents_ingested"] and gold["queries_created"]

        tools = {"repo_tree_summary", "git_recent_commits", "dependency_risk_check"}
        seeded = client.get("/api/mcp/tools").raise_for_status().json()
        assert {item["tool_name"] for item in seeded} >= tools
        client.post(
            "/api/marketplace/install", json={"source_type": "builtin", "source": "local_repo_mcp"}
        ).raise_for_status()
        server = client.get("/api/mcp/servers").raise_for_status().json()[0]
        found = client.post(f"/api/mcp/servers/{server['id']}/discover").raise_for_status().json()
        assert {item["tool_name"] for item in found} >= tools
    print("Passed startup, UI, marketplace, skills, knowledge, gold set and MCP checks.")


if __name__ == "__main__":
    for key in list(os.environ):
        if key.startswith(("DEVSTUDIO_", "DEV_AGENT_")):
            del os.environ[key]
    with TemporaryDirectory() as workspace, chdir(workspace):
        check_installation()
