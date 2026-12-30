# DevStudio HTTP & SSE API Specification

Base URL in development: `http://localhost:8000` (Vite proxies `/api` to `http://localhost:8000`).

## 1. System & Projects
- `GET /api/system/status`
  -> `{ status, version, db_backend, pgvector_configured, pgvector_enabled, pgvector_degraded, pgvector_pending, rag_reranker, sandbox: {...}, counts: { projects, tasks, pending_approvals, workflows, rag_documents, memories_active, skills, marketplace_installed, mcp_servers, llm_traces } }`
- `GET /api/projects` -> `Project[]`
- `POST /api/projects` `{ name, root_path, description?, default_branch? }` -> `Project`
- `DELETE /api/projects/{project_id}` -> `{ deleted: true }`
- `POST /api/projects/{project_id}/scan` -> `ProjectAnalysisResult`

## 2. Business Workflows, Tasks, Approvals & Coach
- `POST /api/tasks`
  Body (`TaskStartRequest`):
  ```json
  {
    "project_id": "prj_...",
    "repo_path": "/path/to/repo",
    "workflow_type": "pr_review | onboarding | architecture_governance",
    "title": "...",
    "actor": "developer",
    "collection": "default",
    "memory_scope_type": "project",
    "memory_scope_id": "default",
    "require_approval": false,
    "diff_text": "",
    "base_branch": "main",
    "target_branch": "HEAD",
    "learning_goal": "...",
    "experience_level": "mid",
    "team_standards": [],
    "focus_areas": []
  }
  ```
  -> `TaskDetail` (`{ id, workflow_type, title, actor, status, input, context, state, checkpoint, pending_node, error, events, artifacts, approvals, created_at, updated_at, completed_at }`)
- `POST /api/tasks?background=true` accepts the same payload. It returns HTTP 202 with the running task after creation. Each process accepts up to four concurrent background starts. HTTP 503 with `Retry-After` indicates the limit was reached. The default POST remains synchronous.
- Built-in task state includes `plan.assignments`, `messages`, `tool_results`, `round`, and `next_role` as the graph advances. The [collaboration guide](agent-collaboration.md) covers routing, approval, and retry.
- `GET /api/tasks?limit=50` returns an array of tasks without relations. Use `summary=true` to skip loading input, context, state and checkpoint data. Accepts `project_id`, `status`, `workflow_type` and a limit of 1–200.
- `GET /api/tasks/page?limit=20&offset=0` returns `{ items, total, offset, limit, pending_count, pending }` from one read snapshot.
  - `items` contains task summaries ordered by `created_at DESC, id DESC`. The default limit is 20 (1–100). Offsets are zero-based. An offset beyond the end returns the last page, or offset 0 for an empty result.
  - Combine exact `project_id`, `workflow_type` and `status` filters with `q` for a literal substring of the title, task ID or actor. The search trims surrounding whitespace and ignores ASCII case. Both task list endpoints include all projects when `project_id` is omitted. An explicit `project_id=` selects tasks with no associated project.
  - `anchor_id` locates a matching task and returns its page. If the task is absent from the filtered results, the supplied offset applies. Check that the requested ID is present before showing an approval form.
  - `pending_count` counts pending approvals matching the project, workflow and search, independently of task status. `pending` contains up to four of the newest such approvals with `id`, `task_id`, `node_name`, `reason`, `title` and `project_id`. To browse the entire queue use `status=waiting_approval`. Fetch a task by ID for its full approval payload, events and reports.
- `GET /api/tasks/{task_id}` -> `TaskDetail`
- `GET /api/tasks/{task_id}/events/stream` -> `text/event-stream` SSE of `harness_events`. Each event ID is its sequence number. The optional `Last-Event-ID` header resumes after that sequence. `agent_message` contains the role, round, kind, recipients, source, model, trace ID, and summary. `agent_tool` includes the tool, query, summary, and evidence. A named `status` event closes the stream at approval or completion, rejection, or failure.
  - On `node_retried`, keep the first `payload.retained_records` entries in the current chronological list of `agent_message` and `agent_tool` records. Append subsequent messages and tool calls to that prefix. The audit log still contains the full event history.
- `POST /api/tasks/{task_id}/approval` `{ approval_id?, decision: "approved" | "rejected", reviewer, comment }` -> `TaskDetail` (auto-resumes multi-agent graph or visual workflow!)
  Supply the pending approval ID from the displayed task to reject stale actions. A decision can be accepted only once. Stale or duplicate decisions return HTTP 400.
- `POST /api/tasks/{task_id}/retry` `{ node_name?, actor }` -> `TaskDetail`
- `GET /api/approvals?status=pending` -> `Approval[]`
- `POST /api/coach/chat` `{ project_id?, repo_path?, question, collection?, actor?, history? }` -> `{ question, answer, citations, active_memories_used, follow_up_questions, llm_trace_id }`

## 3. Visual Workflow Studio (Executable LangGraph Compiler)
- `GET /api/workflows` -> `Workflow[]`
- `POST /api/workflows` `{ name, description, definition: { nodes, edges } }` -> `Workflow`
- `GET /api/workflows/{workflow_id}` -> `Workflow`
- `PUT /api/workflows/{workflow_id}` `{ name, description, definition }` -> `Workflow`
- `DELETE /api/workflows/{workflow_id}` -> `{ deleted: true }`
- `POST /api/workflows/validate` `{ nodes, edges }` -> `{ valid, errors, warnings, node_count, edge_count, topological_order }`
- `POST /api/workflows/{workflow_id}/execute` `{ inputs, actor, project_id?, repo_path? }` -> `WorkflowRun`
- `GET /api/workflow-runs?workflow_id=&limit=30` -> `WorkflowRun[]`

## 4. Governed RAG Knowledge Base & Gold Sets
- `GET /api/rag/collections` -> `Array<{ collection, document_count, current_document_count, chunk_count }>`
- `DELETE /api/rag/collections/{collection}` -> `{ deleted_documents }`
- `POST /api/rag/ingest` `{ collection, documents?: [{ source_path, content, doc_type?, allowed_principals?, metadata? }], directory_path?, allowed_principals? }` -> `{ collection, results, ingested, skipped, mirror_pending }`
- `GET /api/rag/documents?collection=&actor=*&include_history=false` -> `RagDocument[]`
- `POST /api/rag/search` `{ collection, query, top_k, actor, principals?, use_rerank?, include_expired_versions? }` -> `{ query, collection, backend, reranker_used, results: [...] }`
- `GET /api/rag/gold-sets?collection=` -> `GoldSet[]`
- `POST /api/rag/gold-sets` `{ name, collection, query, expected_chunk_ids?, expected_sources?, expected_keywords?, notes? }` -> `GoldSet`
- `DELETE /api/rag/gold-sets/{gold_id}` -> `{ deleted: true }`
- `POST /api/rag/gold-sets/load-default?collection=gold_chunking` -> `{ collection, documents_ingested, gold_sets_loaded }`

## 5. Controlled Long-Term Memory (90-Day Decay & Scope Isolation)
- `POST /api/memory/extract` `{ text, scope_type, scope_id, source_task_id?, use_llm? }` -> `MemoryCandidate[]`
- `GET /api/memory/candidates?scope_type=&scope_id=&status=` -> `MemoryCandidate[]`
- `POST /api/memory/candidates/{candidate_id}/review` `{ reviewer, action: "confirm" | "reject", override_content?, override_category?, replace_conflict? }` -> `{ candidate, memory }` Returns 409 when the candidate has already been reviewed.
- `GET /api/memory/items?scope_type=&scope_id=&status=` -> `MemoryItem[]`
- `POST /api/memory/items/{memory_id}/refresh` `{ actor? }` -> `MemoryItem`
- `PATCH /api/memory/items/{memory_id}` `{ content?, category?, actor? }` -> `MemoryItem`
- `DELETE /api/memory/items/{memory_id}` -> `MemoryItem`
- `POST /api/memory/expire-sweep` `{ as_of? }` -> `{ cutoff, expired_count, expired_ids }` Send an ISO 8601 timestamp with timezone or omit the cutoff. Invalid timestamps return 422.
- `GET /api/memory/audit?memory_id=&limit=50` -> `MemoryAuditLog[]`

## 6. Skills, Strict Approval Isolation & Docker Sandbox
- `GET /api/skills` -> `Skill[]`
- `GET /api/skills/sandbox-status` -> `{ configured_mode, docker_binary_available, docker_daemon_reachable, docker_image, security_constraints: {...} }`
- `POST /api/skills/sandbox-probe` `{ run_self_test?: boolean }` checks Docker availability and optionally runs the isolated self-test.
- `GET /api/skills/{skill_code}` -> `Skill`
- `GET /api/skills/{skill_code}/versions` -> `SkillVersion[]`
- `GET /api/skills/{skill_code}/diff?from_version=&to_version=` -> `{ from_version, to_version, changes }`
- `POST /api/skills/{skill_code}/rollback` `{ version, reason? }` -> `Skill`
- `GET /api/skills/{skill_code}/dependencies` -> `{ satisfied, missing, checks }`
- `GET /api/skills/{skill_code}/approvals` -> `SkillApproval[]` (key = `skill_code:agent_code`)
- `POST /api/skills/{skill_code}/approvals` `{ agent_code: "skill_console" | "workflow_runner" | string, status: "approved" | "rejected" | "revoked", approved_by, reason? }` -> `SkillApproval`
- `POST /api/skills/{skill_code}/invoke` `{ agent_code: "skill_console", inputs, task_id? }` -> `SkillExecutionResult`
- `POST /api/skills/{skill_code}/tests` -> `SkillTestRunResult`
- `GET /api/skills/executions/logs?skill_code=&limit=50` -> `SkillExecutionLog[]`

## 7. Marketplace
- `GET /api/marketplace/catalog` -> `CatalogPackage[]` (covers `skill_pack`, `rag_pack`, `mcp_pack`, `prompt_pack`, `workflow_pack`, `benchmark_pack`)
- `GET /api/marketplace/installed` -> `InstalledPackage[]`
- `POST /api/marketplace/preview` `{ source_type: "builtin" | "local" | "url" | "github" | "skill_md", source }` -> `{ valid, errors, warnings, manifest, manifest_sha256, signature_verified, risk_summary }`
- `POST /api/marketplace/install` `{ source_type, source, auto_approve_console? }` -> `InstalledPackage`
- `DELETE /api/marketplace/packages/{package_code}` -> `{ package_code, status: "uninstalled" }`

## 8. MCP Governance
- `GET /api/mcp/servers` -> `McpServer[]`
- `POST /api/mcp/servers` `McpServerCreate` -> `McpServer`
- `PATCH /api/mcp/servers/{server_id}/toggle?enabled=true` -> `McpServer`
- `DELETE /api/mcp/servers/{server_id}` -> `{ deleted: true }`
- `POST /api/mcp/servers/{server_id}/discover` -> `McpTool[]`
- `GET /api/mcp/tools?server_id=` -> `McpTool[]`
- `POST /api/mcp/tools/{tool_id}/approve` `{ approval_status, approved_by }` -> `McpTool`
- `PATCH /api/mcp/tools/{tool_id}/toggle?enabled=true` -> `McpTool`
- `POST /api/mcp/servers/{server_id}/tools/{tool_name}/invoke` `{ arguments, agent_code? }` -> `{ log_id, status, latency_ms, result }`
- `GET /api/mcp/logs?server_id=&limit=50` -> `McpLog[]`

## 9. LLM Observability & Routing

Remote model IDs can be prefixed with `openai:` or `anthropic:` in primary, fallback, and B variant fields. Bare remote IDs use `DEVSTUDIO_LLM_PROVIDER`. Local rules run offline. See [configuration and migration](model-routing.md).

- `GET /api/llm/providers` → `{ default_provider, default_model, providers: { openai: { host, key_configured }, anthropic: { host, key_configured } } }`. Hostnames exclude credentials, ports, paths and query strings. Presence of a key does not indicate connectivity.
- `POST /api/llm/test` with `{ "model": "anthropic:<model-id>" }` → `{ model, latency_ms }`. Sends a fixed test prompt through only the requested model. No fallback, stored trace or project content. A remote call may incur usage charges. Returns HTTP 502 on provider failure and HTTP 422 on invalid input.
- `GET /api/llm/prompts?agent_code=` -> `PromptVersion[]`
- `POST /api/llm/prompts` `{ prompt_code, agent_code, system_prompt, user_template?, notes? }` -> `PromptVersion`
- `POST /api/llm/prompts/{prompt_code}/activate/{version}` -> `PromptVersion`
- `GET /api/llm/configs` -> `AgentModelConfig[]`
- `PUT /api/llm/configs/{agent_code}` `AgentModelConfigUpdate` -> `AgentModelConfig`
- `GET /api/llm/traces?agent_code=&task_id=&limit=50` -> `LlmTrace[]`
- `GET /api/llm/summary` -> `{ total_calls, success_rate, fallback_rate, total_tokens, total_cost_usd, avg_latency_ms, by_agent, ab_comparison }`

## 10. Benchmark Suite
- `POST /api/benchmarks/run` `{ suite: "rag" | "llm" | "workflow" | "mcp" | "multi_agent" | "all", collection?, top_k?, gold_set_ids? }` -> `BenchmarkRun`
- `GET /api/benchmarks/runs?suite=&limit=30` -> `BenchmarkRun[]`

## Request boundaries

Unknown API routes return JSON 404 even when the SPA is installed. Project names and paths cannot be blank. When a project ID is supplied, it must exist and an optional repository path must resolve to the same root. A conflicting path or unknown ID returns 400. Use the workflow execute endpoint for custom workflows. Both search and benchmark requests require positive integer `top_k` values. Invalid request bodies return 422. MCP discovery reports a failed JSON-RPC exchange as 400 even if older tools are cached.
