import type {
  BenchmarkRun,
  HarnessApproval,
  InstalledPackage,
  LlmAgentConfig,
  LlmProviders,
  LlmPrompt,
  LlmTrace,
  MarketplaceCatalogItem,
  McpServer,
  McpTool,
  MemoryAuditLog,
  MemoryCandidate,
  MemoryItem,
  ProjectRecord,
  RagCollection,
  RagDocument,
  RagGoldSet,
  RagSearchHit,
  SandboxProbeResult,
  SandboxStatus,
  SkillApproval,
  SkillRecord,
  SystemStatus,
  TaskHistoryPage,
  TaskRecord,
  WorkflowDefinition,
  WorkflowRecord,
  WorkflowRunRecord,
} from "../types/api";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body?.detail) msg = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      // ignore json parse failure
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const api = {
  // System & Projects
  getSystemStatus: () => request<SystemStatus>("/api/system/status"),
  listProjects: () => request<ProjectRecord[]>("/api/projects"),
  createProject: (body: { name: string; root_path: string; description?: string; default_branch?: string }) =>
    request<ProjectRecord>("/api/projects", { method: "POST", body: JSON.stringify(body) }),
  deleteProject: (id: string) => request<{ deleted: boolean }>(`/api/projects/${id}`, { method: "DELETE" }),
  scanProject: (id: string) => request<Record<string, any>>(`/api/projects/${id}/scan`, { method: "POST" }),

  // Tasks & Business Workflows
  startTask: (body: Record<string, unknown>) =>
    request<TaskRecord>("/api/tasks?background=true", { method: "POST", body: JSON.stringify(body) }),
  listTasks: (params?: { status?: string; workflow_type?: string; summary?: boolean; project_id?: string; limit?: number }, signal?: AbortSignal) => {
    const q = new URLSearchParams();
    if (params?.status) q.set("status", params.status);
    if (params?.workflow_type) q.set("workflow_type", params.workflow_type);
    if (params?.summary) q.set("summary", "true");
    if (params?.project_id !== undefined) q.set("project_id", params.project_id);
    if (params?.limit !== undefined) q.set("limit", String(params.limit));
    const qs = q.toString();
    return request<TaskRecord[]>(`/api/tasks${qs ? `?${qs}` : ""}`, { signal });
  },
  listTaskPage: (params: {
    status?: string; workflow_type?: string; project_id?: string; q?: string;
    offset: number; limit: number; anchor_id?: string;
  }, signal?: AbortSignal) => {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
      if (value !== undefined) query.set(key, String(value));
    }
    return request<TaskHistoryPage>(`/api/tasks/page?${query}`, { signal });
  },
  getTask: (id: string, signal?: AbortSignal) => request<TaskRecord>(`/api/tasks/${encodeURIComponent(id)}`, { signal }),
  decideApproval: (taskId: string, body: { approval_id?: string; decision: "approved" | "rejected"; reviewer: string; comment: string }) =>
    request<TaskRecord>(`/api/tasks/${taskId}/approval`, { method: "POST", body: JSON.stringify(body) }),
  retryTask: (taskId: string, body: { node_name?: string; actor?: string }) =>
    request<TaskRecord>(`/api/tasks/${taskId}/retry`, { method: "POST", body: JSON.stringify(body) }),
  listApprovals: (status?: string) =>
    request<HarnessApproval[]>(`/api/approvals${status ? `?status=${encodeURIComponent(status)}` : ""}`),
  coachChat: (body: {
    project_id?: string;
    repo_path?: string;
    question: string;
    collection?: string;
    actor?: string;
    memory_scope_type?: "project" | "team" | "user";
    memory_scope_id?: string;
    history?: Array<{ role: string; content: string }>;
  }) => request<Record<string, any>>("/api/coach/chat", { method: "POST", body: JSON.stringify(body) }),

  // Visual Workflows
  listWorkflows: () => request<WorkflowRecord[]>("/api/workflows"),
  createWorkflow: (body: { name: string; description: string; definition: WorkflowDefinition }) =>
    request<WorkflowRecord>("/api/workflows", { method: "POST", body: JSON.stringify(body) }),
  updateWorkflow: (id: string, body: { name: string; description: string; definition: WorkflowDefinition }) =>
    request<WorkflowRecord>(`/api/workflows/${id}`, { method: "PUT", body: JSON.stringify(body) }),
  deleteWorkflow: (id: string) => request<{ deleted: boolean }>(`/api/workflows/${id}`, { method: "DELETE" }),
  validateWorkflow: (definition: WorkflowDefinition) =>
    request<WorkflowRecord["validation"]>("/api/workflows/validate", {
      method: "POST",
      body: JSON.stringify(definition),
    }),
  executeWorkflow: (id: string, body: { inputs: Record<string, unknown>; actor?: string; project_id?: string }) =>
    request<WorkflowRunRecord>(`/api/workflows/${id}/execute`, { method: "POST", body: JSON.stringify(body) }),
  listWorkflowRuns: (workflowId?: string) =>
    request<WorkflowRunRecord[]>(`/api/workflow-runs${workflowId ? `?workflow_id=${workflowId}` : ""}`),

  // RAG
  listRagCollections: () => request<RagCollection[]>("/api/rag/collections"),
  deleteRagCollection: (col: string) =>
    request<{ deleted_documents: number }>(`/api/rag/collections/${encodeURIComponent(col)}`, { method: "DELETE" }),
  ingestRag: (body: Record<string, unknown>) =>
    request<Record<string, any>>("/api/rag/ingest", { method: "POST", body: JSON.stringify(body) }),
  listRagDocuments: (params?: { collection?: string; actor?: string; include_history?: boolean }) => {
    const q = new URLSearchParams();
    if (params?.collection) q.set("collection", params.collection);
    if (params?.actor) q.set("actor", params.actor);
    if (params?.include_history) q.set("include_history", "true");
    const qs = q.toString();
    return request<RagDocument[]>(`/api/rag/documents${qs ? `?${qs}` : ""}`);
  },
  searchRag: (body: {
    collection: string;
    query: string;
    top_k?: number;
    actor?: string;
    use_rerank?: boolean;
  }) =>
    request<{ query: string; collection: string; backend: string; reranker_used: string; results: RagSearchHit[] }>(
      "/api/rag/search",
      { method: "POST", body: JSON.stringify(body) }
    ),
  listGoldSets: (collection?: string) =>
    request<RagGoldSet[]>(`/api/rag/gold-sets${collection ? `?collection=${encodeURIComponent(collection)}` : ""}`),
  createGoldSet: (body: {
    name: string;
    collection: string;
    query: string;
    expected_sources?: string[];
    expected_keywords?: string[];
    notes?: string;
  }) => request<RagGoldSet>("/api/rag/gold-sets", { method: "POST", body: JSON.stringify(body) }),
  deleteGoldSet: (id: string) => request<{ deleted: boolean }>(`/api/rag/gold-sets/${id}`, { method: "DELETE" }),
  loadDefaultGoldSet: (collection = "gold_chunking") =>
    request<Record<string, any>>(`/api/rag/gold-sets/load-default?collection=${encodeURIComponent(collection)}`, {
      method: "POST",
    }),

  // Memory
  extractMemory: (body: {
    text: string;
    scope_type: "user" | "project" | "team";
    scope_id: string;
    use_llm?: boolean;
  }) => request<MemoryCandidate[]>("/api/memory/extract", { method: "POST", body: JSON.stringify(body) }),
  listMemoryCandidates: (status?: string) =>
    request<MemoryCandidate[]>(`/api/memory/candidates${status ? `?status=${status}` : ""}`),
  reviewMemoryCandidate: (
    id: string,
    body: { reviewer: string; action: "confirm" | "reject"; replace_conflict?: boolean }
  ) => request<Record<string, any>>(`/api/memory/candidates/${id}/review`, { method: "POST", body: JSON.stringify(body) }),
  listMemories: (params?: { scope_type?: string; scope_id?: string; status?: string }) => {
    const q = new URLSearchParams();
    if (params?.scope_type) q.set("scope_type", params.scope_type);
    if (params?.scope_id) q.set("scope_id", params.scope_id);
    if (params?.status) q.set("status", params.status);
    const qs = q.toString();
    return request<MemoryItem[]>(`/api/memory/items${qs ? `?${qs}` : ""}`);
  },
  refreshMemory: (id: string, actor = "developer") =>
    request<MemoryItem>(`/api/memory/items/${id}/refresh`, { method: "POST", body: JSON.stringify({ actor }) }),
  updateMemory: (id: string, body: { content?: string; category?: string; actor?: string }) =>
    request<MemoryItem>(`/api/memory/items/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteMemory: (id: string) => request<MemoryItem>(`/api/memory/items/${id}`, { method: "DELETE" }),
  expireMemorySweep: (as_of?: string) =>
    request<{ cutoff: string; expired_count: number; expired_ids: string[] }>("/api/memory/expire-sweep", {
      method: "POST",
      body: JSON.stringify(as_of ? { as_of } : {}),
    }),
  listMemoryAudit: (memoryId?: string) =>
    request<MemoryAuditLog[]>(`/api/memory/audit${memoryId ? `?memory_id=${memoryId}` : ""}`),

  // Skills & Sandbox
  listSkills: () => request<SkillRecord[]>("/api/skills"),
  getSandboxStatus: () => request<SandboxStatus>("/api/skills/sandbox-status"),
  probeSandbox: (run_self_test = false) =>
    request<SandboxProbeResult>("/api/skills/sandbox-probe", {
      method: "POST",
      body: JSON.stringify({ run_self_test }),
    }),
  getSkillVersions: (code: string) => request<Array<Record<string, any>>>(`/api/skills/${code}/versions`),
  diffSkillVersions: (code: string, from_version: string, to_version: string) =>
    request<Record<string, any>>(
      `/api/skills/${code}/diff?from_version=${encodeURIComponent(from_version)}&to_version=${encodeURIComponent(to_version)}`
    ),
  rollbackSkill: (code: string, version: string, reason = "UI rollback") =>
    request<SkillRecord>(`/api/skills/${code}/rollback`, { method: "POST", body: JSON.stringify({ version, reason }) }),
  checkSkillDependencies: (code: string) => request<Record<string, any>>(`/api/skills/${code}/dependencies`),
  listSkillApprovals: (code: string) => request<SkillApproval[]>(`/api/skills/${code}/approvals`),
  setSkillApproval: (
    code: string,
    body: { agent_code: string; status: "approved" | "rejected" | "revoked"; approved_by?: string; reason?: string }
  ) => request<SkillApproval>(`/api/skills/${code}/approvals`, { method: "POST", body: JSON.stringify(body) }),
  invokeSkill: (
    code: string,
    body: { agent_code: string; inputs: Record<string, unknown>; sandbox_override?: "local" | "docker" }
  ) => request<Record<string, any>>(`/api/skills/${code}/invoke`, { method: "POST", body: JSON.stringify(body) }),
  runSkillTests: (code: string) => request<Record<string, any>>(`/api/skills/${code}/tests`, { method: "POST" }),
  listSkillExecutions: (skill_code?: string) =>
    request<Array<Record<string, any>>>(
      `/api/skills/executions/logs${skill_code ? `?skill_code=${encodeURIComponent(skill_code)}` : ""}`
    ),

  // Marketplace
  listMarketplaceCatalog: () => request<MarketplaceCatalogItem[]>("/api/marketplace/catalog"),
  listMarketplaceInstalled: () => request<InstalledPackage[]>("/api/marketplace/installed"),
  previewMarketplace: (body: { source_type: string; source: string }) =>
    request<Record<string, any>>("/api/marketplace/preview", { method: "POST", body: JSON.stringify(body) }),
  installMarketplace: (body: { source_type: string; source: string; auto_approve_console?: boolean }) =>
    request<InstalledPackage>("/api/marketplace/install", { method: "POST", body: JSON.stringify(body) }),
  uninstallMarketplace: (packageCode: string) =>
    request<Record<string, any>>(`/api/marketplace/packages/${encodeURIComponent(packageCode)}`, { method: "DELETE" }),

  // MCP
  listMcpServers: () => request<McpServer[]>("/api/mcp/servers"),
  createMcpServer: (body: Record<string, unknown>) =>
    request<McpServer>("/api/mcp/servers", { method: "POST", body: JSON.stringify(body) }),
  toggleMcpServer: (id: string, enabled: boolean) =>
    request<McpServer>(`/api/mcp/servers/${id}/toggle?enabled=${enabled}`, { method: "PATCH" }),
  deleteMcpServer: (id: string) => request<{ deleted: boolean }>(`/api/mcp/servers/${id}`, { method: "DELETE" }),
  discoverMcpTools: (id: string) => request<McpTool[]>(`/api/mcp/servers/${id}/discover`, { method: "POST" }),
  approveMcpTool: (toolId: string, approval_status: "approved" | "rejected" | "pending") =>
    request<McpTool>(`/api/mcp/tools/${toolId}/approve`, {
      method: "POST",
      body: JSON.stringify({ approval_status, approved_by: "admin" }),
    }),
  toggleMcpTool: (toolId: string, enabled: boolean) =>
    request<McpTool>(`/api/mcp/tools/${toolId}/toggle?enabled=${enabled}`, { method: "PATCH" }),
  invokeMcpTool: (serverId: string, toolName: string, argumentsObj: Record<string, unknown>) =>
    request<Record<string, any>>(`/api/mcp/servers/${serverId}/tools/${encodeURIComponent(toolName)}/invoke`, {
      method: "POST",
      body: JSON.stringify({ arguments: argumentsObj, agent_code: "mcp_console" }),
    }),
  listMcpLogs: () => request<Array<Record<string, any>>>("/api/mcp/logs"),

  // LLM Governance
  getLlmProviders: () => request<LlmProviders>("/api/llm/providers"),
  testLlmModel: (model: string) => request<{ model: string; latency_ms: number }>("/api/llm/test", {
    method: "POST", body: JSON.stringify({ model }),
  }),
  listLlmPrompts: () => request<LlmPrompt[]>("/api/llm/prompts"),
  createLlmPrompt: (body: {
    prompt_code: string;
    agent_code: string;
    system_prompt: string;
    user_template?: string;
    notes?: string;
  }) => request<LlmPrompt>("/api/llm/prompts", { method: "POST", body: JSON.stringify(body) }),
  activateLlmPrompt: (promptCode: string, version: number) =>
    request<LlmPrompt>(`/api/llm/prompts/${encodeURIComponent(promptCode)}/activate/${version}`, { method: "POST" }),
  listLlmConfigs: () => request<LlmAgentConfig[]>("/api/llm/configs"),
  updateLlmConfig: (agentCode: string, body: Record<string, unknown>) =>
    request<LlmAgentConfig>(`/api/llm/configs/${encodeURIComponent(agentCode)}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  listLlmTraces: () => request<LlmTrace[]>("/api/llm/traces"),
  getLlmSummary: () => request<Record<string, any>>("/api/llm/summary"),

  // Benchmarks
  runBenchmark: (body: { suite: string; collection?: string; top_k?: number; gold_set_ids?: string[] }) =>
    request<BenchmarkRun>("/api/benchmarks/run", { method: "POST", body: JSON.stringify(body) }),
  listBenchmarkRuns: () => request<BenchmarkRun[]>("/api/benchmarks/runs"),
};
