from __future__ import annotations

from copy import deepcopy
from unittest.mock import Mock

import pytest

from app.agents.evidence_tools import TOOL_DESCRIPTIONS, execute_tool
from app.config import Settings
from app.persistence.db import Database
from app.providers.rag import RagService


def test_dependency_trace_filters_both_directions_and_cycles():
    graph = {
        "edges": [
            {"source": "app/api", "target": "app/auth"},
            {"source": "app/auth", "target": "app/core"},
            {"source": "app/core", "target": "app/api"},
            {"source": "web", "target": "ui"},
        ],
        "cycles": [["app/api", "app/auth", "app/core", "app/api"], ["web", "ui", "web"]],
    }
    state = {"analysis": {"dependency_graph": graph}}
    before = deepcopy(state)
    result = execute_tool("dependency_trace", state, "AUTH", None)
    assert result["tool"] == "dependency_trace"
    assert result["query"] == "AUTH"
    assert "2 条依赖关系" in result["summary"]
    assert result["evidence"] == [
        "循环依赖 app/api → app/auth → app/core → app/api",
        "app/api → app/auth",
        "app/auth → app/core",
    ]
    assert "web → ui" in execute_tool("dependency_trace", state, "", None)["evidence"]
    assert not execute_tool("dependency_trace", state, "unknown", None)["evidence"]
    assert state == before


def test_change_impact_only_discloses_matching_references_and_gap_locations():
    state = {"review": {
        "changed_files": ["auth.py", "other.py"],
        "changed_symbols": ["verify_token", "report"],
        "impacted_callers": [
            {"file": "server.py", "referenced_symbols": ["verify_token", "report"]},
            {"file": "worker.py", "referenced_symbols": ["report"]},
        ],
        "test_gaps": [{"file": "auth.py", "reason": "sensitive snippet"}],
        "findings": [{"file": "auth.py", "line_preview": "sensitive snippet"}],
        "llm_review": "sensitive snippet",
    }}
    result = execute_tool("change_impact", state, "verify_token", None)
    assert result["evidence"] == ["变更符号 verify_token", "server.py 引用 verify_token"]
    assert execute_tool("change_impact", state, "auth.py", None)["evidence"] == [
        "变更文件 auth.py", "未发现配套测试改动 auth.py",
    ]
    assert "sensitive" not in str(execute_tool("change_impact", state, "", None))
    assert not execute_tool("change_impact", state, "unknown", None)["evidence"]


def test_knowledge_search_enforces_task_acl_and_collection(tmp_path, monkeypatch):
    settings = Settings(_env_file=None, pgvector_dsn="", embedding_api_key="")
    monkeypatch.setattr("app.providers.rag.get_settings", lambda: settings)
    monkeypatch.setattr("app.persistence.db.get_settings", lambda: settings)
    rag = RagService(db=Database(tmp_path / "knowledge.db"))
    rag.ingest_document("project", "guide.md", "支付模块变更需要审批。", allowed_principals=["alice"])
    rag.ingest_document("project", "private.md", "支付模块私有资料。", allowed_principals=["bob"])
    rag.ingest_document("other", "other.md", "支付模块其他资料。", allowed_principals=["alice"])
    state = {
        "actor": "alice", "collection": "project", "title": "检查支付模块",
        "input_payload": {"actor": "bob", "principals": ["bob"], "collection": "other"},
    }
    result = execute_tool("knowledge_search", state, "支付规范", rag)
    assert result["evidence"] == ["guide.md · 支付模块变更需要审批。"]
    assert not execute_tool("knowledge_search", {**state, "actor": "carol"}, "支付规范", rag)["evidence"]


def test_knowledge_search_defaults_to_learning_goal_and_limits_results():
    state = {
        "actor": "alice", "collection": "repo", "workflow_type": "onboarding",
        "title": "学习系统", "input_payload": {"learning_goal": "了解模块架构"},
    }
    rag = Mock()
    rag.search.return_value = {"results": [
        {"source_path": f"guide{i}.md", "content": "架构" * 200, "metadata": {"key": "hidden"}}
        for i in range(10)
    ]}
    result = execute_tool("knowledge_search", state, "", rag)
    rag.search.assert_called_once_with(
        actor="alice", collection="repo", query="了解模块架构", top_k=3, use_rerank=False,
    )
    assert len(result["evidence"]) == 3
    assert max(map(len, result["evidence"])) <= 160
    assert "hidden" not in str(result)
    assert execute_tool("knowledge_search", {**state, "workflow_type": "pr_review"}, "", rag)["query"] == "学习系统"


def test_knowledge_search_refuses_ungrounded_queries_and_missing_scope():
    state = {
        "actor": "alice", "collection": "repo", "title": "审查登录流程",
        "review": {"changed_symbols": ["verify_token"], "llm_review": "unrelated salaries"},
    }
    rag = Mock()
    assert not execute_tool("knowledge_search", state, "unrelated salaries", rag)["evidence"]
    for request in ({**state, "actor": " "}, {**state, "collection": None}):
        assert not execute_tool("knowledge_search", request, "verify_token", rag)["evidence"]
    rag.search.assert_not_called()
    rag.search.return_value = {"results": []}
    result = execute_tool("knowledge_search", state, "verify_token", rag)
    assert result["summary"] and not result["evidence"]
    rag.search.assert_called_once()


@pytest.mark.parametrize("response", [None, {"results": None}, {"results": [{"source_path": "x", "content": " "}]}])
def test_knowledge_search_requires_citable_content(response):
    state = {"actor": "alice", "collection": "repo", "title": "审查登录流程"}
    rag = Mock()
    rag.search.return_value = response
    assert not execute_tool("knowledge_search", state, "登录", rag)["evidence"]
    assert not execute_tool("knowledge_search", state, "登录", None)["evidence"]


def test_tool_allowlist_invalid_queries_and_absent_data():
    assert set(TOOL_DESCRIPTIONS) == {"dependency_trace", "change_impact", "knowledge_search"}
    rag = Mock()
    for name in ("shell", "mcp_tool", "read_file", "knowledge_search.extra", "", None, {}):
        with pytest.raises(ValueError):
            execute_tool(name, {}, "", rag)
    for name in TOOL_DESCRIPTIONS:
        assert not execute_tool(name, {}, "", None)["evidence"]
        state = {"actor": "alice", "collection": "repo", "title": "payment"}
        for query in (None, {"actor": "admin"}, "payment ../file", "/etc/payment", "payment; echo", "payment" * 80):
            result = execute_tool(name, state, query, rag)
            assert result["query"] == "" and result["evidence"] == []
    rag.search.assert_not_called()


def test_large_dependency_results_are_bounded():
    graph = {"edges": [{"source": "x" * 500, "target": str(i)} for i in range(100)]}
    result = execute_tool("dependency_trace", {"analysis": {"dependency_graph": graph}}, "", None)
    assert "100 条" in result["summary"]
    assert 0 < len(result["evidence"]) <= 8
    assert max(map(len, result["evidence"])) <= 160
