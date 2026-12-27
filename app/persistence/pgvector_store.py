from __future__ import annotations

import re
from typing import Any

try:
    import psycopg
    from psycopg.types.json import Jsonb
except ImportError:
    psycopg = None
    Jsonb = None


def _lexical_candidates(query: str) -> tuple[list[str], str]:
    """Bound the extra terms used to find passages for natural-language questions."""
    chinese = re.findall(r"[\u3400-\u9fff]+", query)
    patterns = [f"%{word}%" for word in chinese]
    # Keep an explicit phrase or exclusion intact.
    if '"' in query or re.search(r"(?:^|\s)-\S", query):
        return patterns[:32], ""
    for word in chinese:
        if len(word) > 2:
            patterns.extend(f"%{word[i:i + 2]}%" for i in range(min(len(word) - 1, 32)))
    terms = dict.fromkeys(
        term for term in re.findall(r"[a-z0-9][a-z0-9_]+", query.lower())
        if term not in {"or", "and", "not"}
    )
    # Short keyword searches such as "purple otter" need both words. Only
    # expand longer questions where requiring every word loses useful hits.
    partial = " OR ".join(list(terms)[:32]) if len(terms) >= 4 else ""
    return list(dict.fromkeys(patterns))[:32], partial


class PgVectorStore:
    def __init__(self, dsn: str, embedding_dim: int = 128, require_lexical_match: bool = True) -> None:
        if embedding_dim <= 0:
            raise ValueError("embedding_dim must be positive")
        self.dsn = dsn
        self.embedding_dim = embedding_dim
        self.require_lexical_match = require_lexical_match

    def _connect(self) -> Any:
        if psycopg is None:
            raise RuntimeError("psycopg is required for pgvector support")
        return psycopg.connect(self.dsn, connect_timeout=5)

    def ensure_schema(self) -> None:
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute("CREATE EXTENSION IF NOT EXISTS vector")
                cursor.execute(
                    f"""
                    CREATE TABLE IF NOT EXISTS rag_chunk (
                        id TEXT PRIMARY KEY,
                        collection TEXT NOT NULL,
                        document_id TEXT NOT NULL,
                        source_path TEXT NOT NULL,
                        chunk_index INTEGER NOT NULL DEFAULT 0,
                        parent_chunk_id TEXT,
                        content TEXT NOT NULL,
                        parent_context TEXT NOT NULL DEFAULT '',
                        token_count INTEGER NOT NULL DEFAULT 0,
                        embedding vector({self.embedding_dim}) NOT NULL,
                        metadata_json JSONB NOT NULL DEFAULT '{{}}'::jsonb,
                        allowed_principals JSONB NOT NULL DEFAULT '["*"]'::jsonb,
                        is_current BOOLEAN NOT NULL DEFAULT TRUE,
                        version INTEGER NOT NULL DEFAULT 1,
                        valid_from TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                        valid_to TIMESTAMPTZ,
                        created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    )
                    """
                )
                cursor.execute(
                    "CREATE INDEX IF NOT EXISTS idx_rag_chunk_collection_current "
                    "ON rag_chunk (collection, is_current)"
                )
                cursor.execute(
                    "CREATE INDEX IF NOT EXISTS idx_rag_chunk_document ON rag_chunk (document_id)"
                )
                cursor.execute(
                    "CREATE INDEX IF NOT EXISTS idx_rag_chunk_source "
                    "ON rag_chunk (collection, source_path)"
                )
                cursor.execute(
                    "CREATE INDEX IF NOT EXISTS idx_rag_chunk_acl "
                    "ON rag_chunk USING GIN (allowed_principals)"
                )
                cursor.execute(
                    "CREATE INDEX IF NOT EXISTS idx_rag_chunk_content_fts "
                    "ON rag_chunk USING GIN (to_tsvector('simple', content))"
                )
            conn.commit()

    def upsert_chunks(
        self,
        collection: str,
        document_id: str,
        source_path: str,
        chunks: list[dict[str, Any]],
    ) -> int:
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE rag_chunk
                    SET is_current = FALSE, valid_to = NOW()
                    WHERE collection = %s AND source_path = %s AND is_current = TRUE
                    """,
                    (collection, source_path),
                )
                for chunk in chunks:
                    embedding = [float(value) for value in chunk["embedding"]]
                    if len(embedding) != self.embedding_dim:
                        raise ValueError(
                            f"Expected embedding dimension {self.embedding_dim}, got {len(embedding)}"
                        )
                    vector = "[" + ",".join(format(value, ".12g") for value in embedding) + "]"
                    cursor.execute(
                        """
                        INSERT INTO rag_chunk (
                            id, collection, document_id, source_path, chunk_index, parent_chunk_id,
                            content, parent_context, token_count, embedding, metadata_json,
                            allowed_principals, is_current, version, valid_from, valid_to, created_at
                        ) VALUES (
                            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::vector, %s, %s,
                            TRUE, %s, NOW(), NULL, NOW()
                        )
                        ON CONFLICT (id) DO UPDATE SET
                            collection = EXCLUDED.collection,
                            document_id = EXCLUDED.document_id,
                            source_path = EXCLUDED.source_path,
                            chunk_index = EXCLUDED.chunk_index,
                            parent_chunk_id = EXCLUDED.parent_chunk_id,
                            content = EXCLUDED.content,
                            parent_context = EXCLUDED.parent_context,
                            token_count = EXCLUDED.token_count,
                            embedding = EXCLUDED.embedding,
                            metadata_json = EXCLUDED.metadata_json,
                            allowed_principals = EXCLUDED.allowed_principals,
                            is_current = TRUE,
                            version = EXCLUDED.version,
                            valid_from = NOW(),
                            valid_to = NULL
                        """,
                        (
                            chunk["id"],
                            collection,
                            document_id,
                            source_path,
                            int(chunk.get("chunk_index", 0)),
                            chunk.get("parent_chunk_id"),
                            chunk["content"],
                            chunk.get("parent_context") or "",
                            int(chunk.get("token_count", 0)),
                            vector,
                            Jsonb(chunk.get("metadata") or {}),
                            Jsonb(chunk.get("allowed_principals", ["*"])),
                            int(chunk.get("version") or 1),
                        ),
                    )
            conn.commit()
        return len(chunks)

    def deactivate_documents(self, document_ids: list[str]) -> None:
        """Retire exact document versions without touching a concurrent refresh."""
        if not document_ids:
            return
        with self._connect() as conn:
            conn.execute(
                """UPDATE rag_chunk SET is_current = FALSE, valid_to = NOW()
                   WHERE document_id = ANY(%s::text[]) AND is_current""",
                (document_ids,),
            )

    def hybrid_search(
        self,
        collection: str,
        query: str,
        query_embedding: list[float],
        top_k: int = 5,
        principals: list[str] | None = None,
        include_expired_versions: bool = False,
    ) -> list[dict[str, Any]]:
        if top_k <= 0:
            raise ValueError("top_k must be positive")
        if len(query_embedding) != self.embedding_dim:
            raise ValueError(
                f"Expected query embedding dimension {self.embedding_dim}, got {len(query_embedding)}"
            )
        vector = "[" + ",".join(format(float(value), ".12g") for value in query_embedding) + "]"
        current_clause = "" if include_expired_versions else "AND is_current = TRUE"
        # Hash collisions are not semantic evidence. Match the query terms before ranking.
        # English stemming handles singular/plural variants and common question words.
        language = "english" if self.require_lexical_match else "simple"
        chinese_patterns, partial = _lexical_candidates(query) if self.require_lexical_match else ([], "")
        # websearch_to_tsquery implicitly ANDs words. Also admit partial
        # matches for the downstream reranker, with less weight than full hits.
        partial_score = (
            " + 0.1 * ts_rank_cd(to_tsvector('english', content), websearch_to_tsquery('english', %s))"
            if partial else ""
        )
        lexical_filter = "WHERE lexical_score > 0" if self.require_lexical_match else ""
        sql = f"""
            WITH eligible AS MATERIALIZED (
                SELECT *
                FROM rag_chunk
                WHERE collection = %s
                  {current_clause}
                  AND (
                      allowed_principals @> '["*"]'::jsonb
                      OR allowed_principals ?| %s::text[]
                  )
            ),
            scored AS (
                SELECT e.*,
                       embedding <=> %s::vector AS vector_distance,
                       ts_rank_cd(
                           to_tsvector('{language}', content),
                           websearch_to_tsquery('{language}', %s)
                       ) + CASE
                           WHEN %s <> '' AND strpos(lower(content), lower(%s)) > 0 THEN 1.0
                           WHEN content ILIKE ANY(%s::text[]) THEN 0.1
                           ELSE 0.0
                       END{partial_score} AS lexical_score
                FROM eligible e
            ),
            ranked AS (
                SELECT s.*,
                       ROW_NUMBER() OVER (ORDER BY vector_distance, id) AS vector_rank,
                       ROW_NUMBER() OVER (ORDER BY lexical_score DESC, id) AS text_rank
                FROM scored s
                {lexical_filter}
            )
            SELECT id AS chunk_id,
                   document_id,
                   source_path,
                   content,
                   parent_context,
                   metadata_json,
                   allowed_principals,
                   version,
                   lexical_score AS bm25_score,
                   GREATEST(0.0, 1.0 - vector_distance) AS semantic_score,
                   1.0 / (60.0 + vector_rank) + 1.0 / (60.0 + text_rank) AS rrf_score
            FROM ranked
            ORDER BY rrf_score DESC, chunk_id
            LIMIT %s
        """
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    sql,
                    (
                        collection,
                        principals or [],
                        vector,
                        query,
                        query,
                        query,
                        chinese_patterns,
                        *((partial,) if partial else ()),
                        top_k,
                    ),
                )
                columns = [description.name for description in cursor.description]
                rows = [dict(zip(columns, values)) for values in cursor.fetchall()]
        for row in rows:
            row["metadata"] = row.get("metadata_json") or {}
            row["score"] = float(row["rrf_score"])
            row["rerank_score"] = None
        return rows

    def delete_collection(self, collection: str) -> int:
        with self._connect() as conn:
            with conn.cursor() as cursor:
                cursor.execute("DELETE FROM rag_chunk WHERE collection = %s", (collection,))
                deleted = cursor.rowcount
            conn.commit()
        return deleted
