# DevStudio Architecture & Module Contracts

This document specifies exact interfaces and module boundaries so multiple engineers/agents can build modules in parallel without conflicts.

## Shared Foundation (Already Implemented)
- `app/config.py`: `get_settings() -> Settings`, `reset_settings_cache()`. Env prefix `DEVSTUDIO_`; legacy `DEV_AGENT_` variables are supported when the new variable is unset.
- `app/persistence/db.py`: `Database`, `get_db()`, `init_db(db_path)`, `reset_db_singleton()`, `utc_now_iso()`, `new_id(prefix)`, `to_json()`, `from_json()`.
- `app/schemas/models.py`: All Pydantic request/response schemas.

---

## Module 1: RAG Chunking, Governed Retrieval & pgvector (`app/providers/chunking.py`, `app/providers/rag.py`, `app/persistence/pgvector_store.py`)
Owner: Kimi Code (Task 1)

### `app/providers/chunking.py`
- `ChunkSpec` dataclass/model: `chunk_index: int`, `content: str`, `parent_context: str`, `token_count: int`, `metadata: dict[str, Any]`
- `count_tokens(text: str) -> int` using `tiktoken.get_encoding("cl100k_base")`.
- `detect_doc_type(source_path: str, explicit_type: str | None = None) -> str` returning one of `"markdown"`, `"python"`, `"java"`, `"typescript"`, `"text"`.
- `chunk_document(content: str, source_path: str, doc_type: str | None = None, max_tokens: int = 380, overlap_tokens: int = 60) -> list[ChunkSpec]`:
  - Markdown: split along headings, preserving `heading_path` in `metadata["heading_path"]` and setting `parent_context` to the heading section summary/header path.
  - Python: split along AST class & function/method boundaries (`ast.parse`, fallback gracefully on SyntaxError), preserving `symbol_name`, `symbol_type`, `class_name` in `metadata` and class signature/docstring in `parent_context`.
  - Java & TypeScript/TSX: split along class/interface/enum/function/method/component declaration boundaries, preserving `symbol_name`, `declaration_type` in `metadata` and enclosing type/file header in `parent_context`.
  - Non-code / other text: recursive splitter with local token-hash sentence-to-sentence cosine similarity heuristic to mark semantic boundaries (`metadata["semantic_boundary"] = True/False`).
  - All chunks strictly bounded by `max_tokens` (using `tiktoken` `cl100k_base`) with token overlap `overlap_tokens`.
  - `metadata` always includes `doc_type`, `source_path`, `chunk_strategy`, `parent_index`.

### `app/providers/rag.py`
- `local_hash_embedding(text: str, dim: int = 128) -> list[float]` (deterministic L2-normalized dense vector via token n-gram hashing).
- `embed_text(text: str, dim: int | None = None) -> list[float]` (uses configured OpenAI-compatible embedding API if `DEVSTUDIO_EMBEDDING_API_KEY` set, else falls back cleanly to `local_hash_embedding`).
- `RagService(db: Database | None = None, llm_provider: Any | None = None)`:
  - `ingest_document(collection: str, source_path: str, content: str, doc_type: str | None = None, allowed_principals: list[str] | None = None, metadata: dict[str, Any] | None = None) -> dict[str, Any]`
    - Computes SHA-256 `content_hash`.
    - Incremental indexing: if current version exists with identical `content_hash` AND same `allowed_principals`, returns `{"status": "skipped", "document_id": ..., "version": ..., "chunks_created": 0}`.
    - If changed: sets `is_current=0` and `valid_to=utc_now_iso()` on previous doc and its chunks, inserts new doc with `version = prev_version + 1`, `is_current=1`, chunks via `chunk_document`, computes embeddings, stores chunks (and mirrors to pgvector if `pgvector_dsn` configured).
  - `ingest_directory(collection: str, directory_path: str, allowed_principals: list[str] | None = None) -> dict[str, Any]`
  - `list_documents(collection: str | None = None, actor: str = "*", principals: list[str] | None = None, include_history: bool = False) -> list[dict[str, Any]]` (strictly enforces document-level ACL!).
  - `list_collections() -> list[dict[str, Any]]`
  - `delete_collection(collection: str) -> int`
  - `search(collection: str, query: str, top_k: int = 5, actor: str = "*", principals: list[str] | None = None, use_rerank: bool | None = None, include_expired_versions: bool = False) -> dict[str, Any]`
    - Returns `{"query": ..., "collection": ..., "backend": "sqlite"|"pgvector", "reranker_used": "none"|"llm"|"rrf_fallback", "results": [{"chunk_id", "document_id", "source_path", "content", "parent_context", "score", "bm25_score", "semantic_score", "rrf_score", "rerank_score", "metadata", "version"}]}`.
    - SQLite hybrid retrieval: BM25 + token semantic cosine similarity + RRF fusion.
    - Respects `DEVSTUDIO_RAG_RERANKER=llm` (or `use_rerank=True`) using `llm_provider` if provided, falling back to RRF cleanly on error.
    - Enforces ACL: only returns docs/chunks where `"*"` in `allowed_principals` or intersection with `{actor} | set(principals or [])` is non-empty.
  - Gold Set CRUD & Evaluation helpers:
    - `create_gold_set(...)`, `list_gold_sets(collection: str | None = None)`, `delete_gold_set(gold_id: str)`, `load_default_gold_set(collection: str = "gold_chunking") -> dict[str, Any]` (loads `tests/data/rag_chunking_gold.json` and ingests its corpus into `collection`).
    - `evaluate_gold_sets(collection: str, top_k: int = 3, gold_set_ids: list[str] | None = None, actor: str = "*") -> dict[str, Any]` returning `chunk_hit_rate`, `recall_at_k`, `precision_at_k`, `mrr`, and per-case results.

### `app/persistence/pgvector_store.py`
- `PgVectorStore(dsn: str, embedding_dim: int = 128)`:
  - `ensure_schema()` creating `CREATE EXTENSION IF NOT EXISTS vector;` and `rag_chunk` table with `embedding vector({dim})`, `metadata_json JSONB`, `allowed_principals JSONB`, `is_current BOOLEAN`, `valid_to TIMESTAMPTZ`.
  - `upsert_chunks(collection: str, document_id: str, source_path: str, chunks: list[dict])` (marks old `is_current=FALSE, valid_to=NOW()`, inserts new rows with `embedding`).
  - `hybrid_search(collection: str, query: str, query_embedding: list[float], top_k: int = 5, principals: list[str] | None = None) -> list[dict]` combining pgvector `<=>` vector candidates + BM25/ts_rank + RRF fusion.
  - `delete_collection(collection: str)` for clean test teardown.

---

## Module 2: LLM Provider, MCP Provider & Harness Runtime (`app/providers/llm.py`, `app/providers/mcp.py`, `app/harness/*`)
Owner: Lead Agent

### `app/providers/llm.py`
- `LLMProvider(db: Database | None = None)`:
  - Seeds default prompts & per-agent model configs (`planner`, `analyzer`, `reviewer`, `rag`, `supervisor`, `reporter`, `coach`, `memory`, `skill_runner`, `reranker`).
  - `complete(agent_code: str, user_prompt: str, system_prompt: str | None = None, prompt_code: str | None = None, task_id: str | None = None, force_model: str | None = None, simulate_failure_models: set[str] | None = None, ab_seed: str | None = None, local_response: str | None = None) -> dict[str, Any]`
    - Resolves active prompt version, agent model config, A/B traffic split (`A` vs `B`), automatic fallback chain, records full `llm_traces` row with token counts & estimated cost USD.
  - `test_model(model: str)` checks exactly one route, returning the requested ID and latency without writing to the trace table.
  - `llm_protocols.py` maps OpenAI Chat Completions and Anthropic Messages to non-empty text. Missing credentials, upstream HTTP errors, and unusable output enter the existing fallback chain during normal completions.
  - Prompt CRUD (`create_prompt_version`, `list_prompts`, `activate_prompt_version`), Agent config CRUD (`list_agent_configs`, `update_agent_config`), Traces & analytics (`list_traces`, `get_observability_summary`).

### `app/providers/mcp.py`
- `McpService(db: Database | None = None)`:
  - Seeds built-in local MCP server (`devstudio-local-mcp`, using `scripts/mcp_demo_server.py` stdio JSON-RPC + built-in fallback tools).
  - `register_server`, `list_servers`, `toggle_server`, `discover_tools(server_id)`, `list_tools`, `approve_tool(tool_id, status, approved_by)`, `toggle_tool`, `invoke_tool(server_id_or_name, tool_name, arguments, agent_code)`, `list_logs`.

### `app/harness/*`
- `TaskContext`, `EventStore`, `PolicyEngine`, `ArtifactStore`, `HarnessRuntime`:
  - Manages full task lifecycle: `create_task`, `record_event`, `save_checkpoint`, `request_approval`, `decide_approval`, `save_artifact`, `get_task_detail`, `list_tasks`, `retry_task_node`.

---

## Module 3: Skills Plugin System & Marketplace (`app/skills/*`, `app/marketplace/*`)
Owner: Kimi Code (Task 2)

### `app/skills/`
- `permissions.py`: `ALLOWED_PERMISSIONS = {"safe", "project-read", "llm", "workflow-write", "network", "filesystem"}`, `compute_risk_level(permissions) -> "low"|"medium"|"high"|"critical"`.
- `contracts.py`: `validate_skill_contract(spec: dict) -> tuple[bool, list[str]]` validating `skill_code`, `name`, `execution_type` (`prompt`|`code`|`builtin`), `permissions`, `input_schema`, `output_schema`, `entrypoint`/`prompt_instructions`, and `validate_payload_against_schema(payload, schema)`.
- `approvals.py`: `ApprovalService(db)` with **STRICT** approval key `f"{skill_code}:{agent_code}"` (e.g., `skill_console` vs `workflow_runner`). `is_approved(skill_code, agent_code)`, `set_approval(skill_code, agent_code, status, approved_by, reason)`, `list_approvals(skill_code=None)`. Approving `skill_console` NEVER approves `workflow_runner`.
- `sandbox.py`: `SkillSandboxRunner(settings, llm_provider)`:
  - `get_sandbox_status() -> dict` (reports configured mode `local|docker`, docker binary & daemon availability, image, limits: `--network none`, `--read-only`, memory/cpu/pids/timeout, cap-drop).
  - `build_docker_command(package_dir: Path, entrypoint: str, payload_json: str) -> list[str]` (strict flags: `--rm`, `--network`, `none`, `--read-only`, `--cap-drop`, `ALL`, `--security-opt`, `no-new-privileges`, `--memory`, `--cpus`, `--pids-limit`, read-only volume mount `:ro`).
  - `execute_prompt_skill(skill: dict, inputs: dict) -> dict` (sends `prompt_instructions` + `inputs` to `llm_provider`, never executes code).
  - `execute_code_skill(skill: dict, inputs: dict, sandbox_override: str | None = None) -> dict` (runs in Docker when `sandbox_mode == "docker"`, or isolated subprocess with timeout in `local` mode).
- `registry.py`: `SkillRegistry(db, llm_provider=None, rag_service=None, mcp_service=None)`:
  - `register_skill(spec: dict, changelog: str = "")` (validates contract, saves snapshot into `skill_versions`).
  - `list_skills()`, `get_skill(skill_code)`, `list_versions(skill_code)`, `diff_versions(skill_code, v1, v2)`, `rollback_skill(skill_code, target_version)`.
  - `check_dependencies(skill_code) -> dict` (verifies declared `mcp_tools`, `rag_collections`, `prompt_codes`, `llm_models`).
  - `invoke_skill(skill_code, agent_code, inputs, task_id=None) -> dict` (checks enabled -> strict approval for `skill_code + agent_code` -> input schema -> dependencies -> sandbox execution -> output validation -> persists `skill_executions`).
  - `run_test_cases(skill_code) -> dict` (runs bundled `test_cases` and persists `skill_test_runs`).
  - `list_executions(skill_code=None)`.

### `app/marketplace/`
- `builtin_packs/`: Built-in packs covering all 6 pack types (`skill_pack`, `rag_pack`, `mcp_pack`, `prompt_pack`, `workflow_pack`, `benchmark_pack`), including both a Prompt Skill and an executable Python Code Skill with test cases!
- `skill_md.py`: `convert_skill_md_to_manifest(md_content: str, source_name: str, source_url: str = "") -> dict` (parses YAML frontmatter or markdown sections into a `prompt` skill pack without any executable code).
- `service.py`: `MarketplaceService(db, skill_registry, rag_service=None, mcp_service=None, llm_provider=None)`:
  - `seed_builtin_packs()` (installs built-in core packs on startup cleanly & idempotently).
  - `list_catalog()` (available built-in packs + installed status).
  - `list_installed()` (with trust metadata: `source_url`, `author`, `manifest_sha256`, `signature_verified`, `local_verified`, `install_count`, `installed_resources`).
  - `preview_package(source_type, source) -> dict` (supports `builtin`, `local` dir or `plugin.json`, `url`, `github` style `github:owner/repo`, and `skill_md`; validates contract, computes SHA-256, checks signature & risk permissions).
  - `install_package(source_type, source, auto_approve_console=False) -> dict` (installs skills/rag/mcp/prompts/workflows/benchmarks, records trust info & install count).
  - `uninstall_package(package_code) -> dict`.

---

## Module 4: Multi-Agent System, Memory, Benchmarks, LangGraph & Visual Workflow Compiler
Owner: Lead Agent
- `app/agents/`: `project_analyzer.py`, `code_reviewer.py`, `rag_agent.py`, `memory_agent.py`, `learning_coach.py`, `orchestrator_nodes.py` (`planner`, `supervisor`, `reporter`).
- `app/agents/collaboration.py` validates role order, tool assignments, and supervisor actions. `app/agents/evidence_tools.py` limits lookups to task-specific evidence and the caller's knowledge collection.
- `app/graphs/multi_agent_graph.py`: Real LangGraph `StateGraph` for `pr_review`, `onboarding`, `architecture_governance` integrated with Harness Runtime (checkpoint + human approval pause/resume + retry).
- `app/graphs/workflow_compiler.py`: Validates and compiles visual Workflow JSON (`nodes` & `edges` with conditional branches, parallel fan-out, input/output mapping `{{node.key}}`, skill nodes executing as `workflow_runner`, RAG nodes, MCP nodes, agent nodes, human approval gates) into an executable **LangGraph** `StateGraph`!
- `app/benchmarks/engine.py`: Runs RAG (Gold Set Recall@K, Precision@K, MRR, Chunk Hit), LLM, Workflow, MCP, and Multi-Agent benchmarks.

---

## Module 5: FastAPI Routes (`app/api/`) & Frontend Workbench (`web/`)
- `app/api/`: REST API + SSE stream written by Lead Agent, documented in `docs/API_SPEC.md`.
- `web/`: React + TypeScript + Vite workbench built by Kimi Code (Task 3) against `docs/API_SPEC.md`, then reviewed, built, and verified end-to-end by Lead Agent.
