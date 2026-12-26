# RAG Governance & Evaluation

## Document Chunking Strategy
All chunk boundaries enforce `tiktoken` (`cl100k_base`) token limits and token overlap:
- **Markdown**: Heading-hierarchy aware splitting (`metadata.heading_path`) with parent section context.
- **Python**: `ast.parse` class/function/method splitting preserving symbol & enclosing class metadata.
- **Java / TypeScript / TSX**: Declaration boundary splitting for classes, interfaces, enums, functions, and components.
- **Unstructured / Deployment Text**: Recursive splitter with local token-hash sentence-to-sentence cosine similarity to mark semantic boundaries (`metadata.semantic_boundary`).

## Incremental Indexing & Versioning
- Every document computes a SHA-256 `content_hash`.
- Re-ingesting unchanged content with identical ACL principals is skipped (`status: "skipped"`).
- Re-ingesting modified content marks the previous version `is_current = 0` with `valid_to` timestamp and writes `version + 1` as `is_current = 1`.

## Access Control (ACL) & Hybrid Retrieval
- Documents store `allowed_principals_json` (default `["*"]`). Both document listing and search strictly filter by caller principals.
- Default SQLite backend fuses Okapi BM25 + token-hash semantic similarity via Reciprocal Rank Fusion (RRF).
- For batch ingestion, an omitted or null document ACL inherits the batch ACL. Omitting both defaults to public. An explicit document ACL replaces the batch ACL. Use `["*"]` for public access. An empty or whitespace-only list grants no access.
- Before upgrading, identify earlier batches that relied on inheritance. Re-ingest affected sources with the intended ACL and review access to historical versions separately. The database cannot distinguish an earlier unintended public ACL from an explicit public grant.
- Optional PostgreSQL + `pgvector` backend stores embeddings in `rag_chunk.embedding vector(n)` and fuses vector `<=>` candidates with BM25 via RRF.
- Setting `DEVSTUDIO_RAG_RERANKER=llm` enables LLM reranking with automatic fallback to RRF on error.

## Memory lifecycle and the vector mirror

Expiry, replacement and deletion retire the current SQLite document and chunks in the same transaction as the memory state change. The service then retires that document ID in PostgreSQL. Default search checks the local version and ACL before reranking. If the mirror returns a retired document, the service retries deactivation and uses SQLite for that query. Historical versions remain available for explicit, ACL-filtered history queries.
