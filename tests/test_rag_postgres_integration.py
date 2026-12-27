from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest

from app.agents.memory_agent import MemoryService
from app.config import Settings, reset_settings_cache
from app.persistence.db import Database
from app.persistence.pgvector_store import PgVectorStore
from app.providers.rag import RagService, local_hash_embedding


@pytest.fixture
def pg_service(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    settings = Settings()
    if not settings.test_pgvector:
        pytest.skip("Set DEVSTUDIO_TEST_PGVECTOR=1 to run the pgvector integration test")
    dsn = settings.pgvector_dsn
    if not dsn:
        pytest.skip("DEVSTUDIO_PGVECTOR_DSN is not configured")

    store = PgVectorStore(dsn, embedding_dim=128)
    try:
        store.ensure_schema()
    except Exception as exc:
        pytest.skip(f"PostgreSQL/pgvector is not reachable: {exc}")

    monkeypatch.setenv("DEVSTUDIO_PGVECTOR_DSN", dsn)
    monkeypatch.setenv("DEVSTUDIO_EMBEDDING_API_KEY", "")
    monkeypatch.setenv("DEVSTUDIO_EMBEDDING_DIM", "128")
    reset_settings_cache()
    try:
        service = RagService(Database(tmp_path / "postgres-integration.db"))
        service.pgvector_store = store
        yield service
    finally:
        reset_settings_cache()


def test_pgvector_hybrid_search_versioning_and_acl(pg_service: RagService) -> None:
    collection = f"rag_it_{uuid.uuid4().hex}"
    service = pg_service
    store = service.pgvector_store
    corpus_path = Path(__file__).parent / "data" / "rag_chunking_gold.json"
    corpus = json.loads(corpus_path.read_text(encoding="utf-8"))

    try:
        for document in corpus["documents"]:
            result = service.ingest_document(collection=collection, **document)
            assert result["status"] == "ingested"

        response = service.search(
            collection,
            "How does Reciprocal Rank Fusion combine BM25 and dense vector rankings?",
            top_k=3,
        )
        assert response["backend"] == "pgvector"
        assert response["results"]
        assert response["results"][0]["source_path"] == "docs/rag-architecture.md"
        assert response["results"][0]["rrf_score"] > 0
        assert response["results"][0]["semantic_score"] >= 0

        service.ingest_document(
            collection,
            "private/operations.md",
            "# Restricted\nConfidential purple otter deployment procedure.",
            allowed_principals=["alice", "operations"],
        )
        assert service.search(collection, "purple otter")["results"] == []
        assert service.search(collection, "purple otter", actor="bob")["results"] == []
        permitted = service.search(collection, "purple otter", actor="alice")
        assert permitted["backend"] == "pgvector"
        assert permitted["results"][0]["source_path"] == "private/operations.md"
        delegated = service.search(collection, "purple otter", actor="bob", principals=["operations"])
        assert delegated["results"][0]["source_path"] == "private/operations.md"

        service.ingest_document(collection, "closed.md", "Indigoazure review", allowed_principals=[])
        assert not store.hybrid_search(
            collection, "Indigoazure", local_hash_embedding("Indigoazure"), principals=["*", "alice"]
        )

        original = next(document for document in corpus["documents"] if document["source_path"] == "docs/rag-architecture.md")
        changed = service.ingest_document(
            collection,
            original["source_path"],
            original["content"] + "\n\n## Incident Review\nThe new quartz audit checkpoint improves recovery.\n",
        )
        assert changed["version"] == 2
        current = service.search(collection, "quartz audit checkpoint", top_k=5)
        assert current["results"]
        assert {item["version"] for item in current["results"]} == {2}
        history = service.search(
            collection,
            "quartz audit checkpoint",
            top_k=10,
            include_expired_versions=True,
        )
        architecture_versions = {
            item["version"] for item in history["results"] if item["source_path"] == original["source_path"]
        }
        assert 2 in architecture_versions
        direct_history = store.hybrid_search(
            collection,
            "Reciprocal Rank Fusion",
            local_hash_embedding("Reciprocal Rank Fusion"),
            top_k=100,
            principals=["*"],
            include_expired_versions=True,
        )
        direct_versions = {
            int(item["version"]) for item in direct_history if item["source_path"] == original["source_path"]
        }
        assert direct_versions == {1, 2}
    finally:
        service.delete_collection(collection)


def test_pgvector_agent_queries_allow_partial_terms_within_task_permissions(pg_service: RagService) -> None:
    from app.agents.evidence_tools import execute_tool

    collection = f"agent_{uuid.uuid4().hex}"
    state = {"title": "检查支付模块和 AccessGate", "actor": "alice", "collection": collection}
    try:
        pg_service.ingest_document(collection, "guide.md", "支付模块变更需要审批。", allowed_principals=["alice"])
        pg_service.ingest_document(collection, "guard.py", "class AccessGate: pass", allowed_principals=["alice"])
        pg_service.ingest_document(collection, "private.md", "支付规范 AccessGate", allowed_principals=["bob"])
        for query, source in (("支付规范", "guide.md"), ("How does AccessGate check permissions?", "guard.py")):
            assert pg_service.search(collection, query, actor="alice")["backend"] == "pgvector"
            result = execute_tool("knowledge_search", state, query, pg_service)
            assert len(result["evidence"]) == 1
            assert result["evidence"][0].startswith(source + " · ")
            assert not execute_tool("knowledge_search", {**state, "actor": "carol"}, query, pg_service)["evidence"]
    finally:
        pg_service.delete_collection(collection)


def test_memory_expiry_refresh_and_delete_with_mirror_outage(
    pg_service: RagService, monkeypatch: pytest.MonkeyPatch,
) -> None:
    scope = uuid.uuid4().hex
    collection = f"memory_project_{scope}"
    actor = f"project:{scope}"
    store = pg_service.pgvector_store
    memory = MemoryService(db=pg_service.db, rag_service=pg_service)

    def raw_hits():
        return store.hybrid_search(collection, "indigoberyl", local_hash_embedding("indigoberyl"), principals=[actor])

    def offline(_ids):
        raise OSError("simulated mirror outage")

    try:
        candidate = memory.extract_candidates("I prefer indigoberyl reports.", scope_id=scope)[0]
        item = memory.review_candidate(candidate["id"])["memory"]
        assert len(raw_hits()) == 1
        memory.run_expiry_sweep(item["review_due_at"])
        assert not raw_hits()
        memory.refresh_memory(item["id"])
        assert len(raw_hits()) == 1
        with monkeypatch.context() as patch:
            patch.setattr(store, "deactivate_documents", offline)
            memory.delete_memory(item["id"])
            assert len(raw_hits()) == 1
            hits = pg_service.search(collection, "indigoberyl", actor=actor)
            assert hits["backend"] == "sqlite"
            assert hits["results"] == []
        # Read repair handles both interrupted writes and stale pre-upgrade rows.
        assert not pg_service.search(collection, "indigoberyl", actor=actor)["results"]
        assert not raw_hits()
        assert pg_service.search(collection, "indigoberyl", actor=actor)["backend"] == "pgvector"
    finally:
        pg_service.delete_collection(collection)


def test_pending_mirror_survives_restart_and_replay(pg_service: RagService, monkeypatch: pytest.MonkeyPatch) -> None:
    collection = f"recover_{uuid.uuid4().hex}"
    args = (collection, "item.txt", "indigoberyl")
    try:
        def offline(*_args):
            raise OSError("temporary outage")

        with monkeypatch.context() as patch:
            patch.setattr(pg_service.pgvector_store, "upsert_chunks", offline)
            assert pg_service.ingest_document(*args)["mirror_pending"]
            assert pg_service.ingest_document(*args)["status"] == "skipped"
            assert pg_service.mirror_status()["pgvector_degraded"]
            assert pg_service.mirror_status()["pgvector_pending"] == 1
            result = pg_service.search(collection, "indigoberyl")
            assert result["backend"] == "sqlite" and len(result["results"]) == 1
        restored = RagService(Database(pg_service.db.db_path))
        assert restored.mirror_status()["pgvector_enabled"]
        assert restored.mirror_status()["pgvector_pending"] == 0
        assert restored.ingest_document(*args)["status"] == "skipped"
        result = restored.search(collection, "indigoberyl")
        assert result["backend"] == "pgvector" and len(result["results"]) == 1
    finally:
        pg_service.delete_collection(collection)
