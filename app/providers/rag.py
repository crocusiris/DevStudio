from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import sqlite3
import time
from collections.abc import Callable
from collections import Counter
from pathlib import Path
from typing import Any

import httpx
from filelock import FileLock, Timeout

from app.config import get_settings
from app.persistence.db import Database, from_json, get_db, new_id, to_json, utc_now_iso
from app.providers.chunking import chunk_document, detect_doc_type


_SKIPPED_DIRECTORIES = {".git", ".venv", "node_modules", "dist", "__pycache__"}
_SUPPORTED_SUFFIXES = {
    ".md",
    ".markdown",
    ".py",
    ".java",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".txt",
    ".log",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".cfg",
    ".conf",
    ".xml",
    ".html",
    ".css",
    ".sql",
    ".sh",
    ".bash",
    ".properties",
    ".gradle",
}
_SUPPORTED_NAMES = {"dockerfile", "makefile", "readme", "license", "jenkinsfile"}


_IDENTIFIER_RE = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")
_CAMEL_PART_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z]|[0-9]|$)|[A-Z]?[a-z]+|[0-9]+")
_CODE_INTENT_RE = re.compile(
    r"实现|代码|源码|方法|函数|调用|定义|\b(?:implementation|code|method|function|source)\b",
    re.IGNORECASE,
)
_DOC_INTENT_RE = re.compile(r"文档|说明|架构|设计|原理|\b(?:docs?|documentation|architecture|design)\b", re.IGNORECASE)
_LEXICAL_STOP_TERMS = {
    "a", "an", "and", "are", "does", "for", "how", "in", "is", "of", "or", "the", "to", "what",
    "when", "where", "which", "why", "with", "的", "了", "吗", "呢", "在", "是", "和", "与", "或", "请",
    "如何", "怎么", "什么", "哪里", "哪个", "哪些",
}


def _terms(text: str) -> list[str]:
    normalized: list[str] = []
    for token in re.findall(r"[A-Za-z_$][A-Za-z0-9_$]*|[0-9]+|[\u3400-\u9fff]", text):
        if not _IDENTIFIER_RE.fullmatch(token):
            normalized.append(token.casefold())
            continue
        parts = [part.casefold() for part in _CAMEL_PART_RE.findall(token.replace("_", " ").replace("$", " "))]
        if len(parts) > 1:
            normalized.append(token.casefold())
        normalized.extend(parts)
    features = list(normalized)
    features.extend(f"{left}\u0001{right}" for left, right in zip(normalized, normalized[1:]))
    return features


def _searchable_text(
    source_path: str,
    content: str,
    parent_context: str = "",
    metadata: dict[str, Any] | None = None,
) -> str:
    metadata = metadata or {}
    symbols = [str(metadata.get(key) or "") for key in ("class_name", "symbol_name")]
    return "\n".join(part for part in (source_path, parent_context, *symbols, content) if part)


def _explicit_code_terms(query: str) -> set[str]:
    explicit = set()
    for token in _IDENTIFIER_RE.findall(query):
        has_camel_boundary = bool(re.search(r"[a-z0-9][A-Z]|[A-Z]{2,}(?=[A-Z][a-z]|[0-9]|$)", token))
        is_abbreviation = token.upper() == token and sum(char.isalpha() for char in token) >= 2
        if has_camel_boundary or is_abbreviation or "_" in token:
            explicit.add(token.casefold())
    return explicit


# Existing local-hash embeddings must remain compatible with indexes created before code reranking.
def _hash_terms(text: str) -> list[str]:
    terms = re.findall(
        r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|[0-9]+|[\u3400-\u9fff]",
        text,
    )
    normalized = [term.casefold() for term in terms]
    features = list(normalized)
    features.extend(f"{left}\u0001{right}" for left, right in zip(normalized, normalized[1:]))
    return features


def local_hash_embedding(text: str, dim: int = 128) -> list[float]:
    if dim <= 0:
        raise ValueError("dim must be positive")
    vector = [0.0] * dim
    terms = _hash_terms(text)
    for index, feature in enumerate(terms):
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        bucket = int.from_bytes(digest, "big") % dim
        is_bigram = index >= (len(terms) + 1) // 2
        vector[bucket] += 1.15 if is_bigram else 1.0
    norm = math.sqrt(sum(value * value for value in vector))
    if norm:
        vector = [value / norm for value in vector]
    return vector


def embed_text(text: str, dim: int | None = None) -> list[float]:
    settings = get_settings()
    embedding_dim = dim or settings.embedding_dim
    if not settings.embedding_api_key:
        return local_hash_embedding(text, embedding_dim)
    try:
        with httpx.Client(timeout=settings.llm_timeout_seconds) as client:
            response = client.post(
                settings.embedding_base_url.rstrip("/") + "/embeddings",
                headers={
                    "Authorization": f"Bearer {settings.embedding_api_key}",
                    "Content-Type": "application/json",
                },
                json={"model": settings.embedding_model, "input": text},
            )
            response.raise_for_status()
            values = response.json()["data"][0]["embedding"]
            vector = [float(value) for value in values]
            if len(vector) != embedding_dim or not all(math.isfinite(value) for value in vector):
                raise ValueError("Embedding API returned an invalid vector")
            return vector
    except Exception:
        return local_hash_embedding(text, embedding_dim)


def _normalized_principals(principals: list[str] | None) -> list[str]:
    if principals is None:
        return ["*"]
    normalized = sorted({item.strip() for item in principals if item.strip()})
    return ["*"] if "*" in normalized else normalized


def _acl_allows(allowed: list[str], actor: str, principals: list[str] | None) -> bool:
    if "*" in allowed:
        return True
    identity = {actor, *(principals or [])}
    return bool(set(allowed) & identity)


def _cosine(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if not left_norm or not right_norm:
        return 0.0
    return max(0.0, min(1.0, sum(a * b for a, b in zip(left, right)) / (left_norm * right_norm)))


class RagService:
    def __init__(self, db: Database | None = None, llm_provider: Any | None = None) -> None:
        self.db = db or get_db()
        self.llm_provider = llm_provider
        self.settings = get_settings()
        self.pgvector_store: Any | None = None
        self._term_cache: dict[str, tuple[str, list[str]]] = {}
        self._vector_cache: dict[str, tuple[str, list[float]]] = {}
        self._mirror_failed = False
        self._reconnect_at = 0.0
        if self.settings.pgvector_dsn:
            self._sync_pending()

    def mirror_status(self) -> dict[str, Any]:
        configured = bool(self.settings.pgvector_dsn)
        pending = self.db.fetchone("SELECT COUNT(*) AS n FROM rag_mirror_pending")["n"]
        ready = self.pgvector_store is not None and not self._mirror_failed and not pending
        return {
            "db_backend": "pgvector+sqlite" if ready else "sqlite",
            "pgvector_configured": configured,
            "pgvector_enabled": ready,
            "pgvector_degraded": configured and not ready,
            "pgvector_pending": pending,
        }

    def _connect_mirror(self) -> bool:
        if self.pgvector_store is not None:
            return True
        if not self.settings.pgvector_dsn or time.monotonic() < self._reconnect_at:
            return False
        from app.persistence.pgvector_store import PgVectorStore

        store = PgVectorStore(
            self.settings.pgvector_dsn, self.settings.embedding_dim,
            require_lexical_match=self.settings.embedding_model.lower() == "local-hash-128",
        )
        try:
            store.ensure_schema()
        except Exception:
            self._reconnect_at = time.monotonic() + 5
            logging.getLogger(__name__).warning("Vector mirror unavailable, using SQLite")
            return False
        self.pgvector_store = store
        return True

    def _sync_pending(self) -> bool:
        """Replay committed SQLite chunks without holding a database lock over the network."""
        if not self._connect_mirror():
            return False
        if not self.db.fetchone("SELECT 1 FROM rag_mirror_pending LIMIT 1"):
            return True
        try:
            deadline = time.monotonic() + 30
            with FileLock(f"{self.db.db_path}.mirror.lock", timeout=30):
                while True:
                    docs = self.db.fetchall("""
                        SELECT d.* FROM rag_mirror_pending p JOIN rag_documents d ON d.id = p.document_id
                        ORDER BY p.rowid
                    """)
                    if not docs:
                        self._mirror_failed = False
                        return True
                    if time.monotonic() >= deadline:
                        return False
                    for doc in docs:
                        self._publish_document(doc)
                        self.db.execute("DELETE FROM rag_mirror_pending WHERE document_id = ?", (doc["id"],))
        except Timeout:
            return False
        except Exception:
            self._mirror_failed = True
            logging.getLogger(__name__).warning("Vector mirror write pending, using SQLite")
            return False

    def _publish_document(self, doc: dict[str, Any]) -> None:
        chunks = self.db.fetchall(
            "SELECT * FROM rag_chunks WHERE document_id = ? ORDER BY chunk_index", (doc["id"],)
        )
        for chunk in chunks:
            chunk.update(
                embedding=from_json(chunk["embedding_json"], []),
                metadata=from_json(chunk["metadata_json"], {}),
                allowed_principals=from_json(chunk["allowed_principals_json"], []),
                version=doc["version"],
            )
        self.pgvector_store.upsert_chunks(doc["collection"], doc["id"], doc["source_path"], chunks)
        # Expiry or a newer version may have committed during the network call.
        if not self.db.fetchone("SELECT 1 FROM rag_documents WHERE id = ? AND is_current = 1", (doc["id"],)):
            self.pgvector_store.deactivate_documents([doc["id"]])

    def ingest_document(
        self,
        collection: str,
        source_path: str,
        content: str,
        doc_type: str | None = None,
        allowed_principals: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        *,
        on_indexed: Callable[[sqlite3.Connection, str], None] | None = None,
    ) -> dict[str, Any]:
        result = self._store_document(collection, source_path, content, doc_type, allowed_principals, metadata, on_indexed)
        if self.settings.pgvector_dsn or self.pgvector_store is not None:
            self._sync_pending()
            result["mirror_pending"] = self.db.fetchone(
                "SELECT 1 FROM rag_mirror_pending WHERE document_id = ?", (result["document_id"],)
            ) is not None
        return result

    def _store_document(
        self, collection: str, source_path: str, content: str, doc_type: str | None,
        allowed_principals: list[str] | None, metadata: dict[str, Any] | None,
        on_indexed: Callable[[sqlite3.Connection, str], None] | None,
    ) -> dict[str, Any]:
        content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
        principals = _normalized_principals(allowed_principals)
        def unchanged(current: Any) -> bool:
            return (
                current is not None and current["content_hash"] == content_hash
                and _normalized_principals(from_json(current["allowed_principals_json"], ["*"])) == principals
            )

        def skipped(current: Any) -> dict[str, Any]:
            return {"status": "skipped", "document_id": current["id"],
                    "version": int(current["version"]), "chunks_created": 0}

        key = (collection, source_path)
        find = "SELECT * FROM rag_documents WHERE collection = ? AND source_path = ? AND is_current = 1"
        current = self.db.fetchone(find, key)
        if unchanged(current):
            return skipped(current)

        document_id = new_id("doc")
        resolved_type = detect_doc_type(source_path, doc_type)
        specs = chunk_document(
            content,
            source_path,
            doc_type=resolved_type,
            max_tokens=self.settings.rag_chunk_max_tokens,
            overlap_tokens=self.settings.rag_chunk_overlap_tokens,
        )
        embeddings = [embed_text(spec.content, self.settings.embedding_dim) for spec in specs]
        chunk_ids = [new_id("chk") for _ in specs]
        parent_ids: dict[int, str] = {}
        for spec, chunk_id in zip(specs, chunk_ids):
            parent_ids.setdefault(int(spec.metadata["parent_index"]), chunk_id)

        with self.db.transaction(immediate=True) as conn:
            # Embedding may be slow. Recheck under the write lock after it finishes.
            current = conn.execute(find, key).fetchone()
            if unchanged(current):
                return skipped(current)
            version = conn.execute(
                "SELECT COALESCE(MAX(version), 0) + 1 FROM rag_documents WHERE collection = ? AND source_path = ?",
                key,
            ).fetchone()[0]
            now = utc_now_iso()
            conn.execute(
                """
                UPDATE rag_documents
                SET is_current = 0, valid_to = ?
                WHERE collection = ? AND source_path = ? AND is_current = 1
                """,
                (now, collection, source_path),
            )
            conn.execute(
                """
                UPDATE rag_chunks
                SET is_current = 0
                WHERE collection = ? AND source_path = ? AND is_current = 1
                """,
                (collection, source_path),
            )
            conn.execute(
                """
                INSERT INTO rag_documents (
                    id, collection, source_path, doc_type, version, is_current, content_hash,
                    content, allowed_principals_json, metadata_json, valid_from, valid_to, created_at
                ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, NULL, ?)
                """,
                (
                    document_id,
                    collection,
                    source_path,
                    resolved_type,
                    version,
                    content_hash,
                    content,
                    to_json(principals),
                    to_json(metadata or {}),
                    now,
                    now,
                ),
            )
            for spec, chunk_id, embedding in zip(specs, chunk_ids, embeddings):
                chunk_metadata = {**(metadata or {}), **spec.metadata}
                conn.execute(
                    """
                    INSERT INTO rag_chunks (
                        id, document_id, collection, source_path, chunk_index, parent_chunk_id,
                        content, parent_context, token_count, embedding_json, metadata_json,
                        is_current, allowed_principals_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        chunk_id,
                        document_id,
                        collection,
                        source_path,
                        spec.chunk_index,
                        parent_ids[int(spec.metadata["parent_index"])],
                        spec.content,
                        spec.parent_context,
                        spec.token_count,
                        to_json(embedding),
                        to_json(chunk_metadata),
                        to_json(principals),
                        now,
                    ),
                )

            if on_indexed is not None:
                on_indexed(conn, document_id)
            if self.settings.pgvector_dsn or self.pgvector_store is not None:
                conn.execute("INSERT INTO rag_mirror_pending(document_id) VALUES (?)", (document_id,))

        return {
            "status": "ingested",
            "document_id": document_id,
            "version": version,
            "chunks_created": len(specs),
            "content_hash": content_hash,
            "source_path": source_path,
        }

    def ingest_directory(
        self,
        collection: str,
        directory_path: str,
        allowed_principals: list[str] | None = None,
    ) -> dict[str, Any]:
        root = Path(directory_path).resolve()
        if not root.is_dir():
            raise FileNotFoundError(f"Directory does not exist: {directory_path}")
        results: list[dict[str, Any]] = []
        binary_files = 0
        unsupported_files = 0
        for path in sorted(root.rglob("*")):
            if any(part in _SKIPPED_DIRECTORIES for part in path.relative_to(root).parts):
                continue
            if not path.is_file():
                continue
            if path.suffix.lower() not in _SUPPORTED_SUFFIXES and path.name.lower() not in _SUPPORTED_NAMES:
                unsupported_files += 1
                continue
            try:
                raw = path.read_bytes()
                if b"\x00" in raw:
                    binary_files += 1
                    continue
                content = raw.decode("utf-8")
            except (UnicodeDecodeError, OSError):
                binary_files += 1
                continue
            result = self.ingest_document(
                collection=collection,
                source_path=path.relative_to(root).as_posix(),
                content=content,
                allowed_principals=allowed_principals,
                metadata={"directory_root": str(root)},
            )
            results.append(result)
        return {
            "status": "completed",
            "collection": collection,
            "documents_ingested": sum(item["status"] == "ingested" for item in results),
            "documents_skipped": sum(item["status"] == "skipped" for item in results),
            "chunks_created": sum(item["chunks_created"] for item in results),
            "binary_files_skipped": binary_files,
            "unsupported_files_skipped": unsupported_files,
            "results": results,
        }

    def list_documents(
        self,
        collection: str | None = None,
        actor: str = "*",
        principals: list[str] | None = None,
        include_history: bool = False,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if collection is not None:
            clauses.append("d.collection = ?")
            params.append(collection)
        if not include_history:
            clauses.append("d.is_current = 1")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.db.fetchall(
            f"""
            SELECT d.*, (
                SELECT COUNT(*) FROM rag_chunks c WHERE c.document_id = d.id
            ) AS chunk_count
            FROM rag_documents d
            {where}
            ORDER BY d.collection, d.source_path, d.version DESC
            """,
            tuple(params),
        )
        documents = []
        for row in rows:
            allowed = from_json(row["allowed_principals_json"], ["*"])
            if not _acl_allows(allowed, actor, principals):
                continue
            row["allowed_principals"] = allowed
            row["metadata"] = from_json(row["metadata_json"], {})
            row["is_current"] = bool(row["is_current"])
            documents.append(row)
        return documents

    def list_collections(self) -> list[dict[str, Any]]:
        rows = self.db.fetchall(
            """
            SELECT collection,
                   SUM(CASE WHEN is_current = 1 THEN 1 ELSE 0 END) AS document_count,
                   COUNT(*) AS version_count
            FROM rag_documents
            GROUP BY collection
            ORDER BY collection
            """
        )
        for row in rows:
            chunk_row = self.db.fetchone(
                "SELECT COUNT(*) AS count FROM rag_chunks WHERE collection = ? AND is_current = 1",
                (row["collection"],),
            )
            row["document_count"] = int(row["document_count"] or 0)
            row["version_count"] = int(row["version_count"] or 0)
            row["chunk_count"] = int((chunk_row or {}).get("count") or 0)
        return rows

    def delete_collection(self, collection: str) -> int:
        deleted = self.db.execute("DELETE FROM rag_documents WHERE collection = ?", (collection,))
        self.db.execute("DELETE FROM rag_gold_sets WHERE collection = ?", (collection,))
        if self.pgvector_store is not None:
            try:
                self.pgvector_store.delete_collection(collection)
            except Exception:
                pass
        return deleted

    def deactivate_mirror_documents(self, document_ids: list[str]) -> None:
        if self.pgvector_store is None:
            return
        try:
            self.pgvector_store.deactivate_documents(document_ids)
        except Exception:
            # SQLite remains authoritative. Search retries stale mirror rows.
            logging.getLogger(__name__).warning("Could not retire %d mirrored documents", len(document_ids))

    def _mirror_results_visible(
        self,
        results: list[dict[str, Any]],
        collection: str,
        actor: str,
        principals: list[str] | None,
        include_expired_versions: bool,
    ) -> bool:
        """Check the local version and ACL before passing any snippet to a reranker."""
        ids = {item["document_id"] for item in results}
        if not ids:
            return True
        placeholders = ",".join("?" for _ in ids)
        rows = self.db.fetchall(
            f"""SELECT id, is_current, allowed_principals_json FROM rag_documents
                WHERE collection = ? AND id IN ({placeholders})""",
            (collection, *ids),
        )
        stale = [row["id"] for row in rows if not row["is_current"]]
        if stale and not include_expired_versions:
            self.deactivate_mirror_documents(stale)
            return False
        return len(rows) == len(ids) and all(
            _acl_allows(from_json(row["allowed_principals_json"], []), actor, principals)
            for row in rows
        )

    def search(
        self,
        collection: str,
        query: str,
        top_k: int = 5,
        actor: str = "*",
        principals: list[str] | None = None,
        use_rerank: bool | None = None,
        include_expired_versions: bool = False,
    ) -> dict[str, Any]:
        if top_k <= 0:
            raise ValueError("top_k must be positive")
        rerank_requested = use_rerank is True or (
            use_rerank is None and self.settings.rag_reranker.lower() == "llm"
        )
        candidate_count = max(top_k, min(100, top_k * 4))
        backend = "sqlite"
        if self._sync_pending():
            try:
                dimension = int(getattr(self.pgvector_store, "embedding_dim", self.settings.embedding_dim))
                results = self.pgvector_store.hybrid_search(
                    collection=collection,
                    query=query,
                    query_embedding=embed_text(query, dimension),
                    top_k=candidate_count,
                    principals=sorted({actor, *(principals or [])}),
                    include_expired_versions=include_expired_versions,
                )
                if self._mirror_results_visible(results, collection, actor, principals, include_expired_versions):
                    results = [self._normalize_result(result) for result in results]
                    backend = "pgvector"
                    self._mirror_failed = False
            except Exception:
                self._mirror_failed = True
                logging.getLogger(__name__).warning("Vector search unavailable, using SQLite")
        if backend == "sqlite":
            results = self._sqlite_search(
                collection,
                query,
                candidate_count,
                actor,
                principals,
                include_expired_versions,
            )

        results = self._lexical_rerank(query, results)
        reranker_used = "none"
        if rerank_requested:
            results, reranker_used = self._rerank(query, results)
        return {
            "query": query,
            "collection": collection,
            "backend": backend,
            "reranker_used": reranker_used,
            "results": results[:top_k],
        }

    def _cached_terms(self, row: dict[str, Any]) -> list[str]:
        metadata = from_json(row.get("metadata_json"), {})
        text = _searchable_text(
            row["source_path"],
            row["content"],
            row.get("parent_context") or "",
            metadata,
        )
        cached = self._term_cache.get(row["id"])
        if cached and cached[0] == text:
            return cached[1]
        terms = _terms(text)
        self._term_cache[row["id"]] = (text, terms)
        return terms

    def _cached_vector(self, row: dict[str, Any]) -> list[float]:
        raw = row["embedding_json"] or "[]"
        cached = self._vector_cache.get(row["id"])
        if cached and cached[0] == raw:
            return cached[1]
        vector = from_json(raw, [])
        self._vector_cache[row["id"]] = (raw, vector)
        return vector

    def _sqlite_search(
        self,
        collection: str,
        query: str,
        top_k: int,
        actor: str,
        principals: list[str] | None,
        include_expired_versions: bool,
    ) -> list[dict[str, Any]]:
        current_clause = "" if include_expired_versions else "AND c.is_current = 1 AND d.is_current = 1"
        rows = self.db.fetchall(
            f"""
            SELECT c.*, d.version, d.allowed_principals_json AS document_acl_json
            FROM rag_chunks c
            JOIN rag_documents d ON d.id = c.document_id
            WHERE c.collection = ? {current_clause}
            """,
            (collection,),
        )
        visible = []
        for row in rows:
            allowed = from_json(row["document_acl_json"], ["*"])
            if _acl_allows(allowed, actor, principals):
                visible.append(row)
        if not visible:
            return []

        tokenized = [self._cached_terms(row) for row in visible]
        query_terms = _terms(query)
        query_counts = Counter(query_terms)
        document_frequencies: Counter[str] = Counter()
        for terms in tokenized:
            document_frequencies.update(set(terms))
        average_length = sum(len(terms) for terms in tokenized) / max(1, len(tokenized))
        total_documents = len(visible)
        bm25_scores: list[float] = []
        for terms in tokenized:
            counts = Counter(terms)
            length = len(terms)
            score = 0.0
            for term, query_frequency in query_counts.items():
                frequency = counts.get(term, 0)
                if not frequency:
                    continue
                df = document_frequencies[term]
                inverse_document_frequency = math.log(1 + (total_documents - df + 0.5) / (df + 0.5))
                denominator = frequency + 1.5 * (1 - 0.75 + 0.75 * length / max(1.0, average_length))
                score += inverse_document_frequency * (frequency * 2.5 / denominator) * (1 + math.log(query_frequency))
            bm25_scores.append(score)

        stored_vectors = [self._cached_vector(row) for row in visible]
        dimension = next((len(vector) for vector in stored_vectors if vector), self.settings.embedding_dim)
        query_vector = embed_text(query, dimension)
        query_term_set = set(query_terms)
        semantic_scores = []
        for terms, vector in zip(tokenized, stored_vectors):
            dense_similarity = _cosine(query_vector, vector)
            overlap = len(query_term_set & set(terms)) / max(1, len(query_term_set))
            semantic_scores.append(0.8 * dense_similarity + 0.2 * overlap)

        bm25_order = sorted(range(len(visible)), key=lambda i: (-bm25_scores[i], visible[i]["id"]))
        semantic_order = sorted(range(len(visible)), key=lambda i: (-semantic_scores[i], visible[i]["id"]))
        bm25_ranks = {index: rank for rank, index in enumerate(bm25_order, 1)}
        semantic_ranks = {index: rank for rank, index in enumerate(semantic_order, 1)}
        results = []
        for index, row in enumerate(visible):
            rrf_score = 1 / (60 + bm25_ranks[index]) + 1 / (60 + semantic_ranks[index])
            result = self._normalize_result(
                {
                    **row,
                    "chunk_id": row["id"],
                    "bm25_score": bm25_scores[index],
                    "semantic_score": semantic_scores[index],
                    "rrf_score": rrf_score,
                }
            )
            results.append(result)
        results.sort(key=lambda item: (-item["rrf_score"], item["chunk_id"]))
        if query_terms:
            results = [item for item in results if item["bm25_score"] > 0 or item["semantic_score"] > 0]
        return results[:top_k]

    def _lexical_rerank(self, query: str, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        query_weights: dict[str, float] = {}
        for term in set(_terms(query)):
            parts = term.split("\u0001")
            if term in _LEXICAL_STOP_TERMS or all(part in _LEXICAL_STOP_TERMS for part in parts):
                continue
            if term.isdigit():
                weight = 0.25
            elif "\u0001" in term:
                weight = 1.5
            elif re.fullmatch(r"[\u3400-\u9fff]", term):
                weight = 0.35
            else:
                weight = 1.0
            query_weights[term] = weight
        total_weight = sum(query_weights.values()) or 1.0
        explicit = _explicit_code_terms(query)
        code_intent = bool(_CODE_INTENT_RE.search(query))
        doc_intent = bool(_DOC_INTENT_RE.search(query))
        paths = {
            match.casefold().replace("\\", "/")
            for match in re.findall(
                r"(?<![\w])(?:[A-Za-z0-9_.$-]+/)+[A-Za-z0-9_.$-]+|[A-Za-z0-9_$-]+\.[A-Za-z0-9]+",
                query,
            )
        }

        ranked = []
        for position, item in enumerate(candidates):
            metadata = item.get("metadata") or {}
            searchable = _searchable_text(
                item["source_path"], item["content"], item.get("parent_context") or "", metadata
            )
            terms = set(_terms(searchable))
            body_terms = set(_terms(item["content"]))
            coverage = sum(weight for term, weight in query_weights.items() if term in terms) / total_weight
            body_coverage = sum(weight for term, weight in query_weights.items() if term in body_terms) / total_weight
            lexical_score = 0.45 * coverage + 0.20 * body_coverage

            if explicit:
                exact = {term for term in explicit if term in terms}
                symbols = {
                    str(metadata.get(key) or "").casefold()
                    for key in ("symbol_name", "class_name")
                    if metadata.get(key)
                }
                classes = {str(metadata.get("class_name") or "").casefold()} - {""}
                source_stem = Path(item["source_path"]).stem.casefold()
                lexical_score += 1.35 * len(exact) / len(explicit)
                lexical_score += 0.65 * len(explicit & symbols) / len(explicit)
                lexical_score += 0.25 * len(explicit & classes) / len(explicit)
                lexical_score += 0.20 * (source_stem in explicit) / len(explicit)

            if paths:
                source_path = item["source_path"].casefold().replace("\\", "/")
                source_name = source_path.rsplit("/", 1)[-1]
                path_hits = sum(path in source_path or path == source_name for path in paths)
                lexical_score += 0.9 * path_hits / len(paths)

            if code_intent and not doc_intent and metadata.get("doc_type") in {"java", "python", "typescript"}:
                declaration = str(metadata.get("declaration_type") or metadata.get("symbol_type") or "")
                lexical_score += 0.16 if declaration not in {"class", "interface", "enum", "record", "module", "file"} else 0.08

            combined_score = item["rrf_score"] + 0.02 * lexical_score
            ranked.append((combined_score, item["rrf_score"], position, item))
        ranked.sort(key=lambda entry: (-entry[0], -entry[1], entry[2], entry[3]["chunk_id"]))

        unique = []
        deferred = []
        seen_sources = set()
        for _, _, _, item in ranked:
            source_version = (item["source_path"], item["version"])
            if source_version in seen_sources:
                deferred.append(item)
                continue
            seen_sources.add(source_version)
            unique.append(item)
        # Keep additional passages for a one-file corpus or large top_k.
        return unique + deferred

    def _normalize_result(self, result: dict[str, Any]) -> dict[str, Any]:
        metadata = result.get("metadata")
        if metadata is None:
            metadata = from_json(result.get("metadata_json"), {})
        rrf_score = float(result.get("rrf_score") or 0.0)
        return {
            "chunk_id": result.get("chunk_id") or result.get("id"),
            "document_id": result["document_id"],
            "source_path": result["source_path"],
            "content": result["content"],
            "parent_context": result.get("parent_context") or "",
            "score": float(result.get("score") if result.get("score") is not None else rrf_score),
            "bm25_score": float(result.get("bm25_score") or 0.0),
            "semantic_score": float(result.get("semantic_score") or 0.0),
            "rrf_score": rrf_score,
            "rerank_score": result.get("rerank_score"),
            "metadata": metadata or {},
            "version": int(result.get("version") or 1),
        }

    def _rerank(self, query: str, candidates: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str]:
        if not candidates:
            return candidates, "llm" if self.llm_provider is not None else "rrf_fallback"
        fallback = [dict(item, rerank_score=None) for item in candidates]
        try:
            if self.llm_provider is None:
                raise RuntimeError("No LLM provider configured")
            prompt = "Query: " + query + "\nCandidates:\n" + "\n".join(
                f"[CHUNK:{item['chunk_id']}]\n{item['content'][:2500]}" for item in candidates
            )
            response = self.llm_provider.complete("reranker", prompt)
            raw = response.get("content") if isinstance(response, dict) else response
            if not isinstance(raw, str):
                raise ValueError("Reranker returned no text")
            parsed = self._parse_rerank_json(raw)
            if isinstance(parsed, dict):
                parsed = parsed.get("results") or parsed.get("ranking") or parsed.get("items")
            if not isinstance(parsed, list) or not parsed:
                raise ValueError("Reranker returned an invalid ranking")
            by_id = {item["chunk_id"]: item for item in candidates}
            scores: dict[str, float] = {}
            for entry in parsed:
                if not isinstance(entry, dict) or entry.get("chunk_id") not in by_id:
                    raise ValueError("Reranker returned an unknown chunk")
                score = float(entry["score"])
                if not math.isfinite(score) or entry["chunk_id"] in scores:
                    raise ValueError("Reranker returned an invalid score")
                scores[entry["chunk_id"]] = score
            reranked = []
            for item in candidates:
                updated = dict(item)
                if item["chunk_id"] in scores:
                    updated["rerank_score"] = scores[item["chunk_id"]]
                    updated["score"] = scores[item["chunk_id"]]
                else:
                    updated["rerank_score"] = None
                reranked.append(updated)
            reranked.sort(
                key=lambda item: (
                    item["rerank_score"] is None,
                    -(item["rerank_score"] or 0.0),
                    -item["rrf_score"],
                    item["chunk_id"],
                )
            )
            return reranked, "llm"
        except Exception:
            return fallback, "rrf_fallback"

    @staticmethod
    def _parse_rerank_json(raw: str) -> Any:
        text = raw.strip()
        fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL | re.IGNORECASE)
        if fence:
            text = fence.group(1)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            starts = [index for index in (text.find("["), text.find("{")) if index >= 0]
            if not starts:
                raise
            value, _ = json.JSONDecoder().raw_decode(text[min(starts) :])
            return value

    def create_gold_set(
        self,
        name: str,
        collection: str = "default",
        query: str = "",
        expected_chunk_ids: list[str] | None = None,
        expected_sources: list[str] | None = None,
        expected_keywords: list[str] | None = None,
        notes: str = "",
    ) -> dict[str, Any]:
        gold_id = new_id("gold")
        now = utc_now_iso()
        self.db.execute(
            """
            INSERT INTO rag_gold_sets (
                id, name, collection, query, expected_chunk_ids_json, expected_sources_json,
                expected_keywords_json, notes, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                gold_id,
                name,
                collection,
                query,
                to_json(expected_chunk_ids or []),
                to_json(expected_sources or []),
                to_json(expected_keywords or []),
                notes,
                now,
                now,
            ),
        )
        return self._format_gold(self.db.fetchone("SELECT * FROM rag_gold_sets WHERE id = ?", (gold_id,)))

    def list_gold_sets(self, collection: str | None = None) -> list[dict[str, Any]]:
        if collection is None:
            rows = self.db.fetchall("SELECT * FROM rag_gold_sets ORDER BY created_at, name")
        else:
            rows = self.db.fetchall(
                "SELECT * FROM rag_gold_sets WHERE collection = ? ORDER BY created_at, name",
                (collection,),
            )
        return [self._format_gold(row) for row in rows]

    @staticmethod
    def _format_gold(row: dict[str, Any] | None) -> dict[str, Any]:
        if row is None:
            return {}
        return {
            **row,
            "expected_chunk_ids": from_json(row["expected_chunk_ids_json"], []),
            "expected_sources": from_json(row["expected_sources_json"], []),
            "expected_keywords": from_json(row["expected_keywords_json"], []),
        }

    def delete_gold_set(self, gold_id: str) -> int:
        return self.db.execute("DELETE FROM rag_gold_sets WHERE id = ?", (gold_id,))

    def load_default_gold_set(self, collection: str = "gold_chunking") -> dict[str, Any]:
        path = self.settings.resource_root / "tests" / "data" / "rag_chunking_gold.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        ingest_results = []
        for document in data.get("documents", []):
            ingest_results.append(
                self.ingest_document(
                    collection=collection,
                    source_path=document["source_path"],
                    content=document["content"],
                    doc_type=document.get("doc_type"),
                    allowed_principals=document.get("allowed_principals"),
                    metadata=document.get("metadata"),
                )
            )
        self.db.execute("DELETE FROM rag_gold_sets WHERE collection = ?", (collection,))
        gold_sets = [
            self.create_gold_set(
                name=item["name"],
                collection=collection,
                query=item["query"],
                expected_chunk_ids=item.get("expected_chunk_ids"),
                expected_sources=item.get("expected_sources"),
                expected_keywords=item.get("expected_keywords"),
                notes=item.get("notes", ""),
            )
            for item in data.get("queries", [])
        ]
        return {
            "collection": collection,
            "documents": ingest_results,
            "documents_ingested": sum(item["status"] == "ingested" for item in ingest_results),
            "gold_sets": gold_sets,
            "gold_set_ids": [item["id"] for item in gold_sets],
            "queries_created": len(gold_sets),
        }

    def evaluate_gold_sets(
        self,
        collection: str,
        top_k: int = 3,
        gold_set_ids: list[str] | None = None,
        actor: str = "*",
    ) -> dict[str, Any]:
        if top_k <= 0:
            raise ValueError("top_k must be positive")
        gold_sets = self.list_gold_sets(collection)
        if gold_set_ids is not None:
            selected = set(gold_set_ids)
            gold_sets = [item for item in gold_sets if item["id"] in selected]
        cases = []
        for gold in gold_sets:
            response = self.search(
                collection=collection,
                query=gold["query"],
                top_k=top_k,
                actor=actor,
                use_rerank=False,
            )
            results = response["results"]
            expected_ids = set(gold["expected_chunk_ids"])
            expected_sources = set(gold["expected_sources"])
            expected_keywords = [keyword.casefold() for keyword in gold["expected_keywords"]]

            def relevant(result: dict[str, Any]) -> bool:
                if result["chunk_id"] in expected_ids or result["source_path"] in expected_sources:
                    return True
                if not expected_ids and not expected_sources and expected_keywords:
                    content = (result["content"] + "\n" + result["parent_context"]).casefold()
                    return all(keyword in content for keyword in expected_keywords)
                return False

            hit_flags = [relevant(result) for result in results]
            matched_ids = {result["chunk_id"] for result in results if result["chunk_id"] in expected_ids}
            matched_sources = {result["source_path"] for result in results if result["source_path"] in expected_sources}
            target_count = len(expected_ids) + len(expected_sources)
            if target_count:
                recall = (len(matched_ids) + len(matched_sources)) / target_count
            else:
                recall = float(any(hit_flags))
            precision = sum(hit_flags) / top_k
            reciprocal_rank = next((1.0 / rank for rank, hit in enumerate(hit_flags, 1) if hit), 0.0)
            cases.append(
                {
                    "gold_set_id": gold["id"],
                    "name": gold["name"],
                    "query": gold["query"],
                    "chunk_hit": any(hit_flags),
                    "recall_at_k": recall,
                    "precision_at_k": precision,
                    "reciprocal_rank": reciprocal_rank,
                    "matched_chunk_ids": sorted(matched_ids),
                    "matched_sources": sorted(matched_sources),
                    "result_chunk_ids": [result["chunk_id"] for result in results],
                    "result_sources": [result["source_path"] for result in results],
                }
            )

        count = len(cases)
        summary = {
            "chunk_hit_rate": sum(item["chunk_hit"] for item in cases) / count if count else 0.0,
            "recall_at_k": sum(item["recall_at_k"] for item in cases) / count if count else 0.0,
            "precision_at_k": sum(item["precision_at_k"] for item in cases) / count if count else 0.0,
            "mrr": sum(item["reciprocal_rank"] for item in cases) / count if count else 0.0,
        }
        rounded = {key: round(value, 6) for key, value in summary.items()}
        return {
            **rounded,
            "collection": collection,
            "top_k": top_k,
            "total_cases": count,
            "items": cases,
            "results": cases,
        }
