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
- Optional PostgreSQL + `pgvector` backend stores embeddings in `rag_chunk.embedding vector(n)` and fuses vector `<=>` candidates with BM25 via RRF.
- Setting `DEV_AGENT_RAG_RERANKER=llm` enables LLM reranking with automatic fallback to RRF on error.
