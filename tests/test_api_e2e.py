from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.container import get_container, reset_container
from app.config import reset_settings_cache
from app.main import create_app
from app.persistence.db import init_db


def _make_client(tmp_path: Path) -> TestClient:
    db = init_db(tmp_path / "e2e.db")
    reset_container(db=db)
    app = create_app()
    return TestClient(app)


def test_full_api_e2e_workflows_rag_memory_skills_marketplace_mcp_llm_bench(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    # 1. System status & projects
    st = client.get("/api/system/status")
    assert st.status_code == 200
    assert st.json()["status"] == "ok"
    assert "sandbox" in st.json()

    projs = client.get("/api/projects").json()
    assert len(projs) >= 1
    proj_id = projs[0]["id"]

    # 2. RAG ingest + ACL search + Gold Set load
    ing = client.post(
        "/api/rag/ingest",
        json={
            "collection": "e2e_docs",
            "documents": [
                {
                    "source_path": "public_guide.md",
                    "content": "# Security Guide\nAlways validate skill contracts and enforce approval isolation.",
                    "allowed_principals": ["*"],
                },
                {
                    "source_path": "team_secret.md",
                    "content": "# Internal Policy\nProduction deployment tokens rotate every 24 hours.",
                    "allowed_principals": ["sec-team"],
                },
            ],
        },
    )
    assert ing.status_code == 200
    assert ing.json()["ingested"] == 2

    s_pub = client.post(
        "/api/rag/search",
        json={"collection": "e2e_docs", "query": "deployment tokens rotate", "actor": "guest", "top_k": 5},
    )
    assert s_pub.status_code == 200
    assert all(r["source_path"] != "team_secret.md" for r in s_pub.json()["results"])

    s_sec = client.post(
        "/api/rag/search",
        json={"collection": "e2e_docs", "query": "deployment tokens rotate", "actor": "sec-team", "top_k": 5},
    )
    assert any(r["source_path"] == "team_secret.md" for r in s_sec.json()["results"])

    # 3. Long-term memory extract -> confirm -> refresh
    ext = client.post(
        "/api/memory/extract",
        json={
            "text": "Architecture decision: Always isolate skill_console and workflow_runner approvals.\nI prefer concise governance reports.",
            "scope_type": "project",
            "scope_id": "e2e",
        },
    )
    assert ext.status_code == 200
    cands = ext.json()
    assert len(cands) >= 2
    rev = client.post(
        f"/api/memory/candidates/{cands[0]['id']}/review",
        json={"reviewer": "alice", "action": "confirm"},
    )
    assert rev.status_code == 200
    assert rev.json()["memory"]["status"] == "active"

    # 4. Business workflow with approval gate -> resume
    task_resp = client.post(
        "/api/tasks",
        json={
            "project_id": proj_id,
            "workflow_type": "pr_review",
            "title": "E2E PR Audit",
            "actor": "alice",
            "collection": "e2e_docs",
            "require_approval": True,
            "diff_text": "+++ b/app/demo.py\n+def compute(x):\n+    return x + 1\n",
        },
    )
    assert task_resp.status_code == 200
    task = task_resp.json()
    assert task["status"] == "waiting_approval"

    appr_resp = client.post(
        f"/api/tasks/{task['id']}/approval",
        json={"decision": "approved", "reviewer": "lead", "comment": "Approved in E2E"},
    )
    assert appr_resp.status_code == 200
    assert appr_resp.json()["status"] == "completed"
    assert len(appr_resp.json()["artifacts"]) >= 1

    # 5. Coach Q&A
    coach = client.post(
        "/api/coach/chat",
        json={"project_id": proj_id, "question": "What are the main modules in DevStudio?", "collection": "e2e_docs"},
    )
    assert coach.status_code == 200
    assert coach.json()["answer"]

    # 6. Marketplace SKILL.md install + strict skill approval isolation
    skill_md = "---\nname: Release Notes Helper\ndescription: Summarize release risks\nauthor: qa\nversion: 1.0.0\n---\n# Instructions\nList breaking changes and migration steps.\n"
    prev = client.post("/api/marketplace/preview", json={"source_type": "skill_md", "source": skill_md})
    assert prev.status_code == 200
    assert prev.json()["valid"] is True

    inst = client.post(
        "/api/marketplace/install",
        json={"source_type": "skill_md", "source": skill_md, "auto_approve_console": True},
    )
    assert inst.status_code == 200
    skills = client.get("/api/skills").json()
    assert len(skills) >= 1
    # Find installed skill from SKILL.md
    rel_skill = next(s for s in skills if "release" in s["skill_code"] or "release" in s["name"].lower())
    # Allowed for skill_console
    inv_ok = client.post(
        f"/api/skills/{rel_skill['skill_code']}/invoke",
        json={"agent_code": "skill_console", "inputs": {"text": "PR #12 updates schema"}},
    )
    assert inv_ok.status_code == 200
    # Denied for workflow_runner (strict isolation!)
    inv_denied = client.post(
        f"/api/skills/{rel_skill['skill_code']}/invoke",
        json={"agent_code": "workflow_runner", "inputs": {"text": "PR #12 updates schema"}},
    )
    assert inv_denied.status_code == 403

    # 7. Visual workflow execute
    wfs = client.get("/api/workflows").json()
    assert len(wfs) >= 1
    wf_run = client.post(
        f"/api/workflows/{wfs[0]['id']}/execute",
        json={"inputs": {"diff_text": "+++ b/a.py\n+x = 1\n"}, "actor": "alice"},
    )
    assert wf_run.status_code == 200
    assert wf_run.json()["status"] in {"completed", "waiting_approval"}

    # 8. MCP servers & logs
    srvs = client.get("/api/mcp/servers").json()
    assert len(srvs) >= 1

    # 9. LLM summary & prompts
    llm_sum = client.get("/api/llm/summary").json()
    assert llm_sum["total_calls"] >= 1

    # 10. Benchmark run (RAG)
    bmk = client.post("/api/benchmarks/run", json={"suite": "rag", "collection": "gold_chunking", "top_k": 3})
    assert bmk.status_code == 200
    assert bmk.json()["summary"]["rag"]["recall_at_k"] == 1.0

    # 11. External signed plugin publishing example: preview, verify SHA-256 signature, install, test & approval isolation
    example_dir = str(Path(__file__).resolve().parent.parent / "docs" / "plugin_publishing_example")
    ext_prev = client.post("/api/marketplace/preview", json={"source_type": "local", "source": example_dir})
    assert ext_prev.status_code == 200
    assert ext_prev.json()["valid"] is True
    assert ext_prev.json()["signature_verified"] is True

    ext_inst = client.post(
        "/api/marketplace/install",
        json={"source_type": "local", "source": example_dir, "auto_approve_console": True},
    )
    assert ext_inst.status_code == 200
    assert ext_inst.json()["signature_verified"] is True

    test_run = client.post("/api/skills/external_diff_guard_scan/tests")
    assert test_run.status_code == 200
    assert test_run.json()["passed"] is True

    # Console approved, workflow_runner denied
    ok_call = client.post(
        "/api/skills/external_diff_guard_scan/invoke",
        json={"agent_code": "skill_console", "inputs": {"diff": "+api_key = 'sk-supersecret123456'"}},
    )
    assert ok_call.status_code == 200
    assert ok_call.json()["output"]["alert_count"] == 1
    denied_call = client.post(
        "/api/skills/external_diff_guard_scan/invoke",
        json={"agent_code": "workflow_runner", "inputs": {"diff": "+x = 1"}},
    )
    assert denied_call.status_code == 403



def test_batch_acl_inheritance_explicit_overrides_and_empty_lists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEVSTUDIO_PGVECTOR_DSN", "")
    monkeypatch.setenv("DEVSTUDIO_EMBEDDING_API_KEY", "")
    reset_settings_cache()
    client = _make_client(tmp_path)
    collection = "batch_acl"
    documents = [
        {"source_path": "inherited.md"},
        {"source_path": "null.md", "allowed_principals": None},
        {"source_path": "other.md", "allowed_principals": ["team-b"]},
        {"source_path": "public.md", "allowed_principals": ["*"]},
        {"source_path": "empty.md", "allowed_principals": []},
        {"source_path": "blank.md", "allowed_principals": ["  "]},
    ]
    batch = {
        "collection": collection,
        "allowed_principals": ["team-a"],
        "documents": [{**doc, "content": "citrinesail"} for doc in documents],
    }
    assert client.post("/api/rag/ingest", json=batch).json()["ingested"] == len(documents)

    def check(actor: str, expected: set[str]) -> None:
        params = {"collection": collection, "actor": actor}
        listed = client.get("/api/rag/documents", params=params).json()
        hits = client.post("/api/rag/search", json={**params, "query": "citrinesail", "top_k": 10}).json()
        assert {item["source_path"] for item in listed} == expected
        assert {item["source_path"] for item in hits["results"]} == expected

    check("guest", {"public.md"})
    check("team-a", {"inherited.md", "null.md", "public.md"})
    check("team-b", {"other.md", "public.md"})
    batch["allowed_principals"] = []
    assert client.post("/api/rag/ingest", json=batch).json()["ingested"] == 2
    check("team-a", {"public.md"})
    reset_settings_cache()


def test_ingest_response_does_not_use_unrelated_pending_documents(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _make_client(tmp_path)
    rag = get_container().rag
    original = rag.ingest_document

    def synchronized(*args, **kwargs):
        result = original(*args, **kwargs)
        result["mirror_pending"] = False
        return result

    monkeypatch.setattr(rag, "ingest_document", synchronized)
    monkeypatch.setattr(rag, "mirror_status", lambda: {"pgvector_pending": 1})
    response = client.post("/api/rag/ingest", json={
        "collection": "mirror-response",
        "documents": [{"source_path": "current.md", "content": "current document is synchronized"}],
    })
    assert response.status_code == 200
    assert response.json()["mirror_pending"] is False
