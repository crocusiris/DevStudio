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
- Optional PostgreSQL + `pgvector` storage uses `rag_chunk.embedding vector(n)`. RRF combines vector distance with PostgreSQL text ranking. Local hash embeddings require a lexical match within the authorized collection. For natural-language questions, adjacent pairs of Chinese characters and individual terms from longer English questions can identify additional candidates. Short English keyword searches keep the full keyword requirement. Dense embeddings can also return semantic matches.
- Setting `DEVSTUDIO_RAG_RERANKER=llm` enables LLM reranking with automatic fallback to RRF on error.

## Memory lifecycle and the vector mirror

Expiry, replacement and deletion retire the current SQLite document and chunks in the same transaction as the memory state change. The service then retires that document ID in PostgreSQL. Default search checks the local version and ACL before reranking. If the mirror returns a retired document, the service retries deactivation and uses SQLite for that query. Historical versions remain available for explicit, ACL-filtered history queries.

## Concurrent imports and mirror recovery

Imports recheck the content and ACL after embedding while holding the SQLite write lock. Upgrades retain all rows and renumber versions on sources with duplicate version numbers. Back up the database before opening it with a new version.

With PostgreSQL configured, each new document and a pending mirror record commit together. A pending result means the document is durable in SQLite. Startup, search and repeated ingestion retry pending writes using the stored chunks. Search uses SQLite while the mirror is behind. The status API reports configuration, readiness, degradation and pending count separately. Previously missing mirror rows from versions without this queue require a separate audit.

A memory candidate can be decided once. Repeated decisions return HTTP 409. An explicit expiry cutoff must include a time and UTC offset. Invalid timestamps return HTTP 422 before the sweep starts.
