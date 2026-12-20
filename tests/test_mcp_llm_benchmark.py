from __future__ import annotations

from pathlib import Path

import pytest

from app.benchmarks.engine import BenchmarkEngine
from app.graphs.multi_agent_graph import MultiAgentOrchestrator
from app.graphs.workflow_compiler import WorkflowCompilerService
from app.harness.runtime import HarnessRuntime
from app.persistence.db import Database
from app.providers.llm import LLMProvider
from app.providers.mcp import McpService
from app.providers.rag import RagService


def test_llm_prompt_versioning_fallback_ab_and_traces(tmp_path: Path) -> None:
    db = Database(tmp_path / "llm.db")
    llm = LLMProvider(db=db)

    # Prompt versioning & activation
    v2 = llm.create_prompt_version(
        prompt_code="planner_default",
        agent_code="planner",
        system_prompt="You are Planner v2 with strict governance focus.",
        notes="v2 upgrade",
    )
    assert v2["version"] == 2
    assert v2["is_active"] is True

    # Configure A/B split and fallback chain
    cfg = llm.update_agent_config(
        agent_code="planner",
        primary_model="local-heuristic-v1",
        fallback_models=["local-heuristic-v2", "local-heuristic-v1"],
        ab_enabled=True,
        ab_variant_model="local-heuristic-v2",
        ab_traffic_ratio=0.5,
    )
    assert cfg["ab_enabled"] is True

    # Trigger deterministic A/B sampling across multiple seeds
    variants = set()
    for i in range(12):
        res = llm.complete("planner", f"Plan task {i}", ab_seed=f"seed-{i}")
        variants.add(res["ab_variant"])
    assert variants == {"A", "B"}

    # Fallback test: simulate primary failure -> succeeds on fallback and records fallback_used=True
    fb = llm.complete(
        "planner",
        "Check fallback",
        force_model="broken-primary",
        simulate_failure_models={"broken-primary"},
    )
    assert fb["fallback_used"] is True
    assert fb["model"] == "local-heuristic-v2"

    summary = llm.get_observability_summary()
    assert summary["total_calls"] >= 13
    assert summary["fallback_rate"] > 0.0


def test_mcp_discovery_approval_gating_and_invocation(tmp_path: Path) -> None:
    db = Database(tmp_path / "mcp.db")
    mcp = McpService(db=db)

    servers = mcp.list_servers()
    assert len(servers) >= 1
    srv = servers[0]
    tools = mcp.discover_tools(srv["id"])
    assert any(t["tool_name"] == "repo_tree_summary" for t in tools)

    # Revoke approval on a tool -> invocation must fail with PermissionError
    tool = next(t for t in tools if t["tool_name"] == "repo_tree_summary")
    mcp.approve_tool(tool["id"], "pending", "auditor")
    with pytest.raises(PermissionError):
        mcp.invoke_tool(srv["id"], "repo_tree_summary", {"path": str(tmp_path)})

    # Approve and invoke -> succeeds and writes log
    mcp.approve_tool(tool["id"], "approved", "auditor")
    res = mcp.invoke_tool(srv["id"], "repo_tree_summary", {"path": str(tmp_path)})
    assert res["status"] == "success"
    assert len(mcp.list_logs(server_id=srv["id"])) >= 1


def test_benchmark_engine_all_five_suites(tmp_path: Path) -> None:
    db = Database(tmp_path / "bench.db")
    llm = LLMProvider(db=db)
    rag = RagService(db=db, llm_provider=llm)
    mcp = McpService(db=db)
    harness = HarnessRuntime(db=db)
    wf = WorkflowCompilerService(db=db, harness=harness, llm_provider=llm, rag_service=rag, mcp_service=mcp)
    orch = MultiAgentOrchestrator(harness=harness, llm_provider=llm, rag_service=rag)
    bench = BenchmarkEngine(
        db=db,
        rag_service=rag,
        llm_provider=llm,
        workflow_service=wf,
        mcp_service=mcp,
        orchestrator=orch,
    )

    run = bench.run(suite="all", collection="gold_chunking", top_k=3)
    assert run["status"] == "completed"
    assert run["summary"]["rag"]["recall_at_k"] == 1.0
    assert run["summary"]["llm"]["fallback_verified"] is True
    assert run["summary"]["workflow"]["compile_and_run_status"] == "completed"
    assert run["summary"]["mcp"]["call_success"] is True
    assert run["summary"]["multi_agent"]["status"] == "completed"
