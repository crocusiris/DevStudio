from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.container import get_container, reset_container
from app.config import reset_settings_cache
from app.main import create_app
from app.persistence.db import Database
from app.providers.llm import LLMProvider


def test_multi_hop_fallback_and_total_failure_traces(tmp_path: Path) -> None:
    llm = LLMProvider(Database(tmp_path / "fallback.db"))
    llm.update_agent_config(
        agent_code="planner",
        primary_model="down-model-1",
        fallback_models=["down-model-2", "local-heuristic-v2"],
    )

    recovered = llm.complete(
        "planner",
        "Exercise the complete fallback chain",
        simulate_failure_models={"down-model-1", "down-model-2"},
    )

    assert recovered["fallback_used"] is True
    assert recovered["requested_model"] == "down-model-1"
    assert recovered["model"] == "local-heuristic-v2"
    assert recovered["content"]
    success_trace = next(trace for trace in llm.list_traces("planner") if trace["id"] == recovered["trace_id"])
    assert success_trace["status"] == "success"
    assert success_trace["fallback_used"] is True
    assert "down-model-2" in success_trace["error"]

    all_models = {"down-model-1", "down-model-2", "local-heuristic-v2", "local-heuristic-v1"}
    with pytest.raises(RuntimeError, match="All LLM models failed") as error:
        llm.complete("planner", "Force every candidate to fail", simulate_failure_models=all_models)
    assert "local-heuristic-v1" in str(error.value)

    error_trace = llm.list_traces("planner")[0]
    assert error_trace["status"] == "error"
    assert error_trace["fallback_used"] is True
    assert error_trace["requested_model"] == "down-model-1"
    assert "local-heuristic-v1" in error_trace["error"]
    assert error_trace["response_preview"] == ""


def test_prompt_versions_roll_back_to_v1_for_completion(tmp_path: Path) -> None:
    llm = LLMProvider(Database(tmp_path / "prompts.db"))

    v2 = llm.create_prompt_version("planner_default", "planner", "Planner version two", notes="v2")
    v3 = llm.create_prompt_version("planner_default", "planner", "Planner version three", notes="v3")
    assert (v2["version"], v3["version"]) == (2, 3)
    assert llm.get_prompt("planner_default")["version"] == 3

    activated = llm.activate_prompt_version("planner_default", 1)
    assert activated["version"] == 1
    assert activated["is_active"] is True
    result = llm.complete("planner", "Verify active prompt rollback", force_model="local-heuristic-v1")

    assert result["prompt_code"] == "planner_default"
    assert result["prompt_version"] == 1
    trace = next(item for item in llm.list_traces("planner") if item["id"] == result["trace_id"])
    assert trace["prompt_version"] == 1


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("DEVSTUDIO_LLM_API_KEY", "")
    monkeypatch.setenv("DEVSTUDIO_EMBEDDING_API_KEY", "")
    monkeypatch.setenv("DEVSTUDIO_PGVECTOR_DSN", "")
    monkeypatch.setenv("DEVSTUDIO_RAG_RERANKER", "none")
    monkeypatch.setenv("DEVSTUDIO_SKILL_SANDBOX", "local")
    reset_settings_cache()
    reset_container(db=Database(tmp_path / "llm-bench.db"))
    yield TestClient(create_app())
    reset_settings_cache()


def test_deterministic_ab_split_via_config_api_and_summary(client: TestClient) -> None:
    updated = client.put(
        "/api/llm/configs/planner",
        json={
            "primary_model": "local-heuristic-v1",
            "fallback_models": ["local-heuristic-v2"],
            "temperature": 0.0,
            "max_tokens": 512,
            "ab_enabled": True,
            "ab_variant_model": "local-heuristic-v2",
            "ab_traffic_ratio": 0.5,
            "prompt_code": "planner_default",
        },
    )
    assert updated.status_code == 200
    assert updated.json()["ab_enabled"] is True

    results = [
        get_container().llm.complete("planner", f"A/B request {index}", ab_seed=f"contract-seed-{index}")
        for index in range(20)
    ]
    variants = {result["ab_variant"] for result in results}
    assert variants == {"A", "B"}
    assert all(result["model"] == ("local-heuristic-v2" if result["ab_variant"] == "B" else "local-heuristic-v1") for result in results)
    repeated_seed = [
        get_container().llm.complete("planner", "Repeat deterministic seed", ab_seed="stable-seed")["ab_variant"]
        for _ in range(2)
    ]
    assert repeated_seed[0] == repeated_seed[1]

    summary_response = client.get("/api/llm/summary")
    assert summary_response.status_code == 200
    comparison = summary_response.json()["ab_comparison"]
    assert comparison["A"]["calls"] > 0
    assert comparison["B"]["calls"] > 0
    for variant in ("A", "B"):
        assert comparison[variant]["success_rate"] == 1.0
        assert comparison[variant]["avg_latency_ms"] >= 0


def test_gold_set_crud_through_http_api(client: TestClient) -> None:
    created = client.post(
        "/api/rag/gold-sets",
        json={
            "name": "contract-gold-set",
            "collection": "contract-gold",
            "query": "approval checkpoints",
            "expected_sources": ["runtime.md"],
            "expected_keywords": ["approval", "checkpoint"],
            "notes": "CRUD integration coverage",
        },
    )
    assert created.status_code == 200
    gold = created.json()
    assert gold["id"]
    assert gold["expected_keywords"] == ["approval", "checkpoint"]

    listed = client.get("/api/rag/gold-sets", params={"collection": "contract-gold"})
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [gold["id"]]

    deleted = client.delete(f"/api/rag/gold-sets/{gold['id']}")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True, "id": gold["id"]}
    assert client.get("/api/rag/gold-sets", params={"collection": "contract-gold"}).json() == []
    assert client.delete(f"/api/rag/gold-sets/{gold['id']}").status_code == 404


def test_every_benchmark_suite_and_all_run_through_http_with_history_filters(client: TestClient) -> None:
    suites = ["rag", "llm", "workflow", "mcp", "multi_agent", "all"]
    run_ids = []

    for suite in suites:
        response = client.post(
            "/api/benchmarks/run",
            json={"suite": suite, "collection": "gold_chunking", "top_k": 3},
        )
        assert response.status_code == 200, response.text
        run = response.json()
        assert run["suite"] == suite
        assert run["status"] == "completed"
        expected_details = {"rag", "llm", "workflow", "mcp", "multi_agent"} if suite == "all" else {suite}
        assert set(run["details"]) == expected_details
        assert set(run["summary"]) == expected_details
        run_ids.append(run["id"])

        history = client.get("/api/benchmarks/runs", params={"suite": suite})
        assert history.status_code == 200
        assert [item["id"] for item in history.json()] == [run["id"]]
        assert all(item["suite"] == suite for item in history.json())

    all_history = client.get("/api/benchmarks/runs", params={"limit": 20})
    assert all_history.status_code == 200
    assert {item["id"] for item in all_history.json()} == set(run_ids)
