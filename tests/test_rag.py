from __future__ import annotations

import json
import math
import re
import threading
import time
from pathlib import Path
from typing import Any

import pytest
import tiktoken
from filelock import FileLock

from app.config import reset_settings_cache
from app.persistence.db import Database
from app.providers.chunking import chunk_document, count_tokens, detect_doc_type
from app.providers.rag import RagService, local_hash_embedding


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Database:
    monkeypatch.setenv("DEVSTUDIO_EMBEDDING_API_KEY", "")
    monkeypatch.setenv("DEVSTUDIO_PGVECTOR_DSN", "")
    monkeypatch.setenv("DEVSTUDIO_RAG_RERANKER", "none")
    reset_settings_cache()
    database = Database(tmp_path / "rag.db")
    yield database
    reset_settings_cache()


def test_local_hash_embedding_is_deterministic_normalized_and_bilingual() -> None:
    english = local_hash_embedding("HybridRetriever combines BM25 and dense_vectors")
    chinese = local_hash_embedding("混合检索支持中文字符和中文二元词组")
    assert english == local_hash_embedding("HybridRetriever combines BM25 and dense_vectors")
    assert chinese == local_hash_embedding("混合检索支持中文字符和中文二元词组")
    assert english != chinese
    assert len(english) == len(chinese) == 128
    assert math.isclose(sum(value * value for value in english), 1.0)
    assert math.isclose(sum(value * value for value in chinese), 1.0)
    assert len(local_hash_embedding("small", dim=17)) == 17
    assert local_hash_embedding("") == [0.0] * 128
    assert detect_doc_type("component.tsx") == "typescript"
    assert detect_doc_type("notes.markdown") == "markdown"
    assert detect_doc_type("unknown", "py") == "python"


def test_markdown_preserves_full_heading_path_and_section_intro() -> None:
    content = """# Architecture
Top-level introduction.
## RAG Pipeline
Pipeline introduction explains ingestion.
### Reranking
Reranker introduction explains fallback.
Detailed reranking evidence.
## Versioning
Versions retain audit history.
"""
    chunks = chunk_document(content, "architecture.md")
    reranking = next(chunk for chunk in chunks if "Detailed reranking" in chunk.content)
    assert reranking.metadata["heading_path"] == "Architecture > RAG Pipeline > Reranking"
    assert reranking.metadata["heading_level"] == 3
    assert "Architecture > RAG Pipeline > Reranking" in reranking.parent_context
    assert "Reranker introduction explains fallback" in reranking.parent_context
    assert {chunk.metadata["doc_type"] for chunk in chunks} == {"markdown"}
    assert all(chunk.metadata["parent_index"] >= 0 for chunk in chunks)


def test_python_ast_splits_classes_methods_async_functions_and_syntax_fallback() -> None:
    content = '''"""Pipeline module documentation."""
import asyncio

class Pipeline:
    """Enclosing class documentation."""
    region = "eu"

    def retrieve(self, query):
        return query

    async def refresh(self):
        await asyncio.sleep(0)

async def scheduled_refresh():
    await asyncio.sleep(0)
'''
    chunks = chunk_document(content, "pipeline.py")
    by_symbol = {chunk.metadata["symbol_name"]: chunk for chunk in chunks}
    assert by_symbol["Pipeline"].metadata["symbol_type"] == "class"
    assert by_symbol["retrieve"].metadata["symbol_type"] == "method"
    assert by_symbol["retrieve"].metadata["class_name"] == "Pipeline"
    assert by_symbol["refresh"].metadata["symbol_type"] == "async_method"
    assert by_symbol["scheduled_refresh"].metadata["symbol_type"] == "async_function"
    assert "Enclosing class documentation" in by_symbol["retrieve"].parent_context
    assert "Pipeline module documentation" in by_symbol["retrieve"].parent_context

    fallback = chunk_document("def broken(:\n    pass", "broken.py")
    assert len(fallback) == 1
    assert fallback[0].metadata["chunk_strategy"] == "python_syntax_fallback"
    assert "could not be parsed" in fallback[0].parent_context


def test_java_and_typescript_declaration_chunking() -> None:
    java = """package demo;
public class SearchService {
    private String index;
    public String search(String query) {
        return query.strip();
    }
    public void close() { index = null; }
}
"""
    java_chunks = chunk_document(java, "SearchService.java")
    assert any(chunk.metadata["symbol_name"] == "SearchService" and chunk.metadata["declaration_type"] == "class" for chunk in java_chunks)
    search = next(chunk for chunk in java_chunks if chunk.metadata["symbol_name"] == "search")
    assert search.metadata["declaration_type"] == "method"
    assert search.metadata["class_name"] == "SearchService"
    assert "class SearchService" in search.parent_context
    assert any(chunk.metadata["symbol_name"] == "close" for chunk in java_chunks)

    typescript = """export interface Chunk { id: string; }
export class Retriever {
    async search(query: string): Promise<string> { return query; }
}
export function fuseRankings(): number { return 60; }
export const Dashboard = () => { return null; };
"""
    ts_chunks = chunk_document(typescript, "retriever.ts")
    declarations = {(chunk.metadata["symbol_name"], chunk.metadata["declaration_type"]) for chunk in ts_chunks}
    assert ("Chunk", "interface") in declarations
    assert ("Retriever", "class") in declarations
    assert ("search", "method") in declarations
    assert ("fuseRankings", "function") in declarations
    assert ("Dashboard", "export_function") in declarations
    assert all("retriever.ts" in chunk.parent_context for chunk in ts_chunks)


def test_text_semantic_boundaries_and_empty_content() -> None:
    content = (
        "Cats chase velvet ribbons through the quiet living room. "
        "Cats and ribbons share the same playful scene.\n\n"
        "量子部署需要检查向量维度与访问控制。数据库迁移回滚还必须保留审计记录。"
    )
    chunks = chunk_document(content, "mixed-notes.txt")
    assert len(chunks) >= 2
    assert chunks[0].metadata["semantic_boundary"] is False
    assert any(chunk.metadata["semantic_boundary"] is True for chunk in chunks[1:])
    assert all(isinstance(chunk.metadata["semantic_boundary"], bool) for chunk in chunks)
    assert all(chunk.metadata["chunk_strategy"] == "semantic_text" for chunk in chunks)
    assert chunk_document("  \n", "empty.txt") == []


def test_tiktoken_limit_overlap_and_parent_links(db: Database) -> None:
    body = "\n".join(f'    value_{index} = "alpha beta gamma delta {index}"' for index in range(90))
    content = f"def long_segment():\n{body}\n    return locals()\n"
    max_tokens, overlap = 48, 11
    chunks = chunk_document(content, "long.py", max_tokens=max_tokens, overlap_tokens=overlap)
    assert len(chunks) > 3
    assert all(chunk.token_count <= max_tokens for chunk in chunks)
    assert all(count_tokens(chunk.content) == chunk.token_count for chunk in chunks)
    encoding = tiktoken.get_encoding("cl100k_base")
    for previous, current in zip(chunks, chunks[1:]):
        assert previous.metadata["parent_index"] == current.metadata["parent_index"]
        previous_tokens = encoding.encode(previous.content)
        current_tokens = encoding.encode(current.content)
        assert previous_tokens[-overlap:] == current_tokens[:overlap]

    service = RagService(db)
    service.settings.rag_chunk_max_tokens = max_tokens
    service.settings.rag_chunk_overlap_tokens = overlap
    service.ingest_document("limits", "long.py", content)
    rows = db.fetchall("SELECT * FROM rag_chunks WHERE collection = 'limits' ORDER BY chunk_index")
    assert rows[0]["parent_chunk_id"] == rows[0]["id"]
    assert all(row["parent_chunk_id"] == rows[0]["id"] for row in rows)
    assert all(row["token_count"] <= max_tokens for row in rows)
    with pytest.raises(ValueError):
        chunk_document(content, "long.py", max_tokens=20, overlap_tokens=20)


def test_incremental_indexing_versions_and_valid_to(db: Database) -> None:
    service = RagService(db)
    first = service.ingest_document(
        "versions",
        "guide.md",
        "# Runbook\nObsolete needle instructions.",
        allowed_principals=["team", "alice"],
    )
    skipped = service.ingest_document(
        "versions",
        "guide.md",
        "# Runbook\nObsolete needle instructions.",
        allowed_principals=["alice", "team", "alice"],
    )
    assert first["version"] == 1
    assert skipped == {
        "status": "skipped",
        "document_id": first["document_id"],
        "version": 1,
        "chunks_created": 0,
    }

    second = service.ingest_document("versions", "guide.md", "# Runbook\nFresh needle instructions.")
    assert second["version"] == 2
    old = db.fetchone("SELECT * FROM rag_documents WHERE id = ?", (first["document_id"],))
    assert old["is_current"] == 0
    assert old["valid_to"] is not None
    old_chunks = db.fetchall("SELECT * FROM rag_chunks WHERE document_id = ?", (first["document_id"],))
    assert old_chunks and all(chunk["is_current"] == 0 for chunk in old_chunks)

    current = service.search("versions", "needle", actor="alice")
    assert current["results"] and {result["version"] for result in current["results"]} == {2}
    history = service.search(
        "versions", "obsolete needle", actor="alice", include_expired_versions=True
    )
    assert {result["version"] for result in history["results"]} == {1, 2}
    assert len(service.list_documents("versions", actor="alice")) == 1
    assert len(service.list_documents("versions", actor="alice", include_history=True)) == 2


def test_document_acl_filters_listing_and_search_with_delegated_principals(db: Database) -> None:
    service = RagService(db)
    service.ingest_document("secure", "public.md", "# Public\nShared retrieval handbook.")
    service.ingest_document(
        "secure",
        "private.md",
        "# Private\nConfidential zanzibar deployment credentials policy.",
        allowed_principals=["alice", "engineering"],
    )
    assert [doc["source_path"] for doc in service.list_documents("secure")] == ["public.md"]
    assert {doc["source_path"] for doc in service.list_documents("secure", actor="alice")} == {"private.md", "public.md"}
    assert {doc["source_path"] for doc in service.list_documents("secure", actor="bob", principals=["engineering"])} == {"private.md", "public.md"}
    assert service.search("secure", "zanzibar")["results"] == []
    assert service.search("secure", "zanzibar", actor="bob")["results"] == []
    assert service.search("secure", "zanzibar", actor="alice")["results"][0]["source_path"] == "private.md"
    delegated = service.search("secure", "zanzibar", actor="bob", principals=["engineering"])
    assert delegated["results"][0]["source_path"] == "private.md"


def test_sqlite_hybrid_retrieval_exposes_component_and_rrf_scores(db: Database) -> None:
    service = RagService(db)
    service.ingest_document("hybrid", "target.md", "# Search\nZanzibar lexical retrieval uses dense embeddings and BM25.")
    service.ingest_document("other", "ignored.md", "Zanzibar but in another collection.")
    service.ingest_document("hybrid", "other.py", "def unrelated():\n    return 'ordinary database backup'\n")
    response = service.search("hybrid", "zanzibar BM25 dense embeddings", top_k=2)
    assert response["backend"] == "sqlite"
    assert response["reranker_used"] == "none"
    assert response["results"][0]["source_path"] == "target.md"
    result = response["results"][0]
    assert result["bm25_score"] > 0
    assert result["semantic_score"] > 0
    assert result["rrf_score"] > 0
    assert result["score"] == result["rrf_score"]
    assert result["metadata"]["source_path"] == "target.md"


def test_code_symbol_path_reranking_and_source_diversity(db: Database) -> None:
    service = RagService(db)
    service.ingest_document(
        "code",
        "inventory/InventoryReservationService.java",
        """package inventory;
public class InventoryReservationService {
    private StockGateway stockGateway;
    public boolean reserveStock(String sku, int quantity) {
        return stockGateway.reserve(sku, quantity);
    }
    public boolean checkACL(String principal) {
        return stockGateway.isAllowed(principal);
    }
}
""",
    )
    service.ingest_document(
        "code",
        "docs/reservation-notes.md",
        "# Reservation notes\nInventoryReservationService 的代码实现说明与 ACL 鉴权背景。",
    )
    service.ingest_document(
        "code",
        "audit/StockAuditService.java",
        """public class StockAuditService {
    public boolean reserveStock(String sku) {
        return auditLog.record(sku);
    }
}
""",
    )

    implementation = service.search(
        "code", "InventoryReservationService.reserveStock 的代码实现", top_k=3
    )["results"]
    assert implementation[0]["source_path"] == "inventory/InventoryReservationService.java"
    assert implementation[0]["metadata"]["symbol_name"] == "reserveStock"
    assert len({item["source_path"] for item in implementation}) == len(implementation)

    by_path = service.search("code", "inventory/InventoryReservationService.java 在哪里", top_k=1)
    assert by_path["results"][0]["source_path"] == "inventory/InventoryReservationService.java"
    abbreviation = service.search("code", "ACL checkACL 代码实现", top_k=1)["results"]
    assert abbreviation[0]["metadata"]["symbol_name"] == "checkACL"


def test_code_ranking_backfills_passages_from_one_document(db: Database) -> None:
    service = RagService(db)
    service.ingest_document(
        "guide", "guide.md",
        "# Startup\nStartup order depends on config.\n\n# Shutdown\nShutdown order reverses startup.",
    )
    results = service.search("guide", "Startup order", top_k=2)["results"]
    assert len({item["chunk_id"] for item in results}) == 2
    assert {item["source_path"] for item in results} == {"guide.md"}


def test_chinese_partial_terms_keep_markdown_document_recall(db: Database) -> None:
    service = RagService(db)
    service.ingest_document(
        "docs",
        "guides/retrieval-governance.md",
        "# 检索治理\n部署开放流量前，需要检查访问控制与向量维度，并保留审计记录。",
    )
    service.ingest_document(
        "docs",
        "security/AccessControlService.java",
        """public class AccessControlService {
    public boolean permits(String principal) {
        return principal != null;
    }
}
""",
    )
    results = service.search("docs", "部署前如何检查访问控制和向量维度？", top_k=2)["results"]
    assert results[0]["source_path"] == "guides/retrieval-governance.md"


class SuccessfulReranker:
    def __init__(self) -> None:
        self.calls = 0

    def complete(self, agent_code: str, prompt: str) -> dict[str, str]:
        self.calls += 1
        assert agent_code == "reranker"
        chunk_ids = re.findall(r"\[CHUNK:([^\]]+)\]", prompt)
        return {
            "content": json.dumps(
                [
                    {"chunk_id": chunk_id, "score": float(len(chunk_ids) - index)}
                    for index, chunk_id in enumerate(reversed(chunk_ids))
                ]
            )
        }


class BrokenReranker:
    def complete(self, agent_code: str, prompt: str) -> dict[str, str]:
        raise RuntimeError("provider unavailable")


class InvalidReranker:
    def complete(self, agent_code: str, prompt: str) -> dict[str, str]:
        return {"content": "this is not JSON"}


def test_llm_reranker_success_path(db: Database) -> None:
    provider = SuccessfulReranker()
    service = RagService(db, llm_provider=provider)
    service.ingest_document("rerank", "one.md", "# One\nCommon retrieval language and unique alpha.")
    service.ingest_document("rerank", "two.md", "# Two\nCommon retrieval language and unique beta.")
    baseline = service.search("rerank", "common retrieval", top_k=2, use_rerank=False)
    reranked = service.search("rerank", "common retrieval", top_k=2, use_rerank=True)
    assert provider.calls == 1
    assert reranked["reranker_used"] == "llm"
    assert [item["chunk_id"] for item in reranked["results"]] == list(
        reversed([item["chunk_id"] for item in baseline["results"]])
    )
    assert reranked["results"][0]["rerank_score"] > reranked["results"][1]["rerank_score"]


@pytest.mark.parametrize("provider", [BrokenReranker(), InvalidReranker()], ids=["exception", "invalid_json"])
def test_reranker_failures_return_original_rrf_order(db: Database, provider: Any) -> None:
    service = RagService(db, llm_provider=provider)
    service.ingest_document("rerank", "one.md", "# One\nCommon retrieval language and unique alpha.")
    service.ingest_document("rerank", "two.md", "# Two\nCommon retrieval language and unique beta.")
    baseline = service.search("rerank", "common retrieval", top_k=2, use_rerank=False)
    response = service.search("rerank", "common retrieval", top_k=2, use_rerank=True)
    assert response["reranker_used"] == "rrf_fallback"
    assert [item["chunk_id"] for item in response["results"]] == [item["chunk_id"] for item in baseline["results"]]
    assert all(item["rerank_score"] is None for item in response["results"])


def test_ingest_directory_skips_binary_unsupported_and_dependency_directories(db: Database, tmp_path: Path) -> None:
    root = tmp_path / "corpus"
    root.mkdir()
    (root / "docs").mkdir()
    (root / "docs" / "guide.md").write_text("# Guide\nReadable knowledge.", encoding="utf-8")
    (root / "module.py").write_text("def answer():\n    return 42\n", encoding="utf-8")
    (root / "binary.txt").write_bytes(b"abc\x00def")
    (root / "image.png").write_bytes(b"png")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "ignored.js").write_text("const ignored = true;", encoding="utf-8")
    service = RagService(db)
    first = service.ingest_directory("directory", str(root))
    second = service.ingest_directory("directory", str(root))
    assert first["documents_ingested"] == 2
    assert first["binary_files_skipped"] == 1
    assert first["unsupported_files_skipped"] == 1
    assert second["documents_skipped"] == 2
    assert {doc["source_path"] for doc in service.list_documents("directory")} == {"docs/guide.md", "module.py"}


def test_gold_set_crud_and_default_recall_at_three(db: Database) -> None:
    service = RagService(db)
    created = service.create_gold_set(
        name="temporary",
        collection="custom",
        query="retrieval",
        expected_sources=["guide.md"],
        expected_keywords=["retrieval"],
    )
    assert service.list_gold_sets("custom")[0]["id"] == created["id"]
    assert service.delete_gold_set(created["id"]) == 1
    assert service.list_gold_sets("custom") == []

    loaded = service.load_default_gold_set()
    assert loaded["documents_ingested"] == 4
    assert loaded["queries_created"] == 11
    evaluation = service.evaluate_gold_sets("gold_chunking", top_k=3)
    assert evaluation["total_cases"] == 11
    assert evaluation["chunk_hit_rate"] == 1.0
    assert evaluation["recall_at_k"] == 1.0
    assert 0.0 < evaluation["precision_at_k"] <= 1.0
    assert 1.0 / 3.0 <= evaluation["mrr"] <= 1.0
    assert all(item["chunk_hit"] for item in evaluation["items"])

    selected = service.evaluate_gold_sets(
        "gold_chunking", top_k=3, gold_set_ids=loaded["gold_set_ids"][:2]
    )
    assert selected["total_cases"] == 2
    assert selected["recall_at_k"] == 1.0


def test_collection_listing_and_delete_cascade(db: Database) -> None:
    service = RagService(db)
    service.ingest_document("alpha", "one.md", "# One\nAlpha knowledge.")
    service.ingest_document("alpha", "two.py", "def two():\n    return 2\n")
    service.ingest_document("beta", "three.txt", "Beta knowledge.")
    collections = {item["collection"]: item for item in service.list_collections()}
    assert collections["alpha"]["document_count"] == 2
    assert collections["alpha"]["chunk_count"] >= 2
    deleted = service.delete_collection("alpha")
    assert deleted == 2
    assert service.list_documents("alpha") == []
    assert db.fetchall("SELECT * FROM rag_chunks WHERE collection = 'alpha'") == []
    assert {item["collection"] for item in service.list_collections()} == {"beta"}


def test_mirror_sync_waits_for_other_worker_before_selecting_backend(db: Database) -> None:
    class Store:
        def __init__(self) -> None:
            self.documents = {}

        def upsert_chunks(self, _collection, document_id, _source_path, chunks):
            self.documents[document_id] = chunks
            return len(chunks)

    service = RagService(db)
    service.settings = service.settings.model_copy(update={"pgvector_dsn": "configured"})
    store = Store()
    service.pgvector_store = store
    document = service._store_document("mirror-lock", "document.md", "synchronous mirror content", None, None, None, None)
    mirror_lock = FileLock(f"{db.db_path}.mirror.lock")
    mirror_lock.acquire()
    result = []
    worker = threading.Thread(target=lambda: result.append(service._sync_pending()))
    worker.start()
    try:
        time.sleep(0.1)
        assert worker.is_alive()
    finally:
        mirror_lock.release()
    worker.join(timeout=2)
    assert result == [True]
    assert store.documents[document["document_id"]]
    assert db.fetchone("SELECT 1 FROM rag_mirror_pending") is None

    service._store_document("mirror-lock", "other.md", "unrelated pending document", None, None, None, None)
    db.execute("DELETE FROM rag_mirror_pending WHERE document_id = ?", (document["document_id"],))
    service._sync_pending = lambda: False
    skipped = service.ingest_document("mirror-lock", "document.md", "synchronous mirror content")
    assert skipped["status"] == "skipped"
    assert skipped["mirror_pending"] is False
