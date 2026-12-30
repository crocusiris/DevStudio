export type PageId =
  | "workspace"
  | "tasks"
  | "workflows"
  | "rag"
  | "memory"
  | "skills"
  | "marketplace"
  | "mcp"
  | "llm"
  | "benchmark";

export type BusinessWorkflowType = "pr_review" | "onboarding" | "architecture_governance";

export interface SystemStatus {
  status: string;
  version: string;
  db_backend: string;
  pgvector_enabled: boolean;
  pgvector_configured: boolean;
  pgvector_degraded: boolean;
  pgvector_pending: number;
  rag_reranker: string;
  sandbox: SandboxStatus;
  counts: {
    projects: number;
    tasks: number;
    pending_approvals: number;
    workflows: number;
    rag_documents: number;
    memories_active: number;
    skills: number;
    marketplace_installed: number;
    mcp_servers: number;
    llm_traces: number;
  };
}

export interface SandboxStatus {
  configured_mode: string;
  docker_binary_available: boolean;
  docker_daemon_reachable: boolean;
  docker_version?: string;
  docker_image: string;
  docker_image_cached?: boolean;
  security_constraints: {
    network: string;
    read_only_root: boolean;
    read_only_package_mount: boolean;
    cap_drop: string[];
    no_new_privileges: boolean;
    memory_limit: string;
    cpu_limit: string;
    pids_limit: number;
    timeout_seconds: number;
  };
}

export interface SandboxProbeResult {
  status: SandboxStatus;
  self_test_requested: boolean;
  self_test_ran: boolean;
  self_test_passed: boolean | null;
  command_preview: string[];
  stdout: string;
  stderr: string;
  duration_ms: number;
  message: string;
}

export interface ProjectRecord {
  id: string;
  name: string;
  root_path: string;
  description: string;
  default_branch: string;
  created_at: string;
  updated_at: string;
}

export interface HarnessEvent {
  id: string;
  task_id: string;
  seq: number;
  event_type: string;
  node_name: string;
  actor: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface HarnessArtifact {
  id: string;
  task_id: string;
  project_id?: string | null;
  artifact_type: string;
  title: string;
  content_format: string;
  content: string;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface HarnessApproval {
  id: string;
  task_id: string;
  node_name: string;
  status: "pending" | "approved" | "rejected";
  reason: string;
  requested_payload: Record<string, unknown>;
  reviewer?: string | null;
  comment?: string | null;
  created_at: string;
  decided_at?: string | null;
}

export interface TaskRecord {
  id: string;
  project_id?: string | null;
  workflow_type: string;
  title: string;
  actor: string;
  status: "pending" | "running" | "waiting_approval" | "completed" | "failed" | "rejected";
  input: Record<string, unknown>;
  context: Record<string, unknown>;
  state: Record<string, unknown>;
  checkpoint: Record<string, unknown>;
  pending_node?: string | null;
  error?: string | null;
  events?: HarnessEvent[];
  artifacts?: HarnessArtifact[];
  approvals?: HarnessApproval[];
  created_at: string;
  updated_at: string;
  completed_at?: string | null;
}

export interface TaskHistoryPage {
  items: TaskRecord[];
  total: number;
  offset: number;
  limit: number;
  pending_count: number;
  pending: Array<Pick<HarnessApproval, "id" | "task_id" | "node_name" | "reason">
    & Pick<TaskRecord, "title" | "project_id">>;
}

export interface WorkflowNode {
  id: string;
  type:
    | "start"
    | "agent"
    | "skill"
    | "rag_query"
    | "mcp_tool"
    | "condition"
    | "human_approval"
    | "parallel"
    | "end";
  label: string;
  position: { x: number; y: number };
  config: Record<string, unknown>;
  input_mapping?: Record<string, string>;
  output_mapping?: Record<string, string>;
}

export interface WorkflowEdge {
  id: string;
  source: string;
  target: string;
  condition?: string | null;
  label?: string;
}

export interface WorkflowDefinition {
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
  metadata?: Record<string, unknown>;
}

export interface WorkflowRecord {
  id: string;
  name: string;
  description: string;
  version: number;
  definition: WorkflowDefinition;
  validation: {
    valid: boolean;
    errors: string[];
    warnings: string[];
    node_count?: number;
    edge_count?: number;
    topological_order?: string[];
    compile_preview?: {
      topological_layers: string[][];
      parallel_groups: Array<{ source: string; targets: string[] }>;
      conditional_routers: Array<{
        node_id: string;
        branches: Array<{ edge_id: string; target: string; condition: string }>;
      }>;
      template_warnings: string[];
    };
  };
  created_at: string;
  updated_at: string;
}

export interface WorkflowRunRecord {
  id: string;
  workflow_id: string;
  task_id: string;
  status: string;
  inputs: Record<string, unknown>;
  outputs: Record<string, unknown>;
  node_statuses: Record<string, string>;
  taken_edges?: string[];
  io_traces?: Record<
    string,
    {
      resolved_inputs: Record<string, unknown>;
      output_mapping: Record<string, string>;
      output_keys: string[];
      raw_output_keys: string[];
    }
  >;
  task?: TaskRecord;
  created_at: string;
  completed_at?: string | null;
}

export interface RagCollection {
  collection: string;
  document_count: number;
  version_count?: number;
  chunk_count: number;
}

export interface RagDocument {
  id: string;
  collection: string;
  source_path: string;
  doc_type: string;
  version: number;
  is_current: boolean;
  content_hash: string;
  allowed_principals: string[];
  chunk_count?: number;
  valid_from: string;
  valid_to?: string | null;
  created_at: string;
}

export interface RagSearchHit {
  chunk_id: string;
  document_id: string;
  source_path: string;
  content: string;
  parent_context: string;
  score: number;
  bm25_score: number;
  semantic_score: number;
  rrf_score: number;
  rerank_score?: number | null;
  metadata: Record<string, unknown>;
  version: number;
}

export interface RagGoldSet {
  id: string;
  name: string;
  collection: string;
  query: string;
  expected_chunk_ids: string[];
  expected_sources: string[];
  expected_keywords: string[];
  notes: string;
  created_at: string;
}

export interface MemoryCandidate {
  id: string;
  scope_type: "user" | "project" | "team";
  scope_id: string;
  category: "stable_rule" | "architecture_decision" | "preference" | "convention";
  content: string;
  extractor: string;
  quality_score: number;
  conflict_memory_id?: string | null;
  conflict_summary: string;
  status: string;
  created_at: string;
}

export interface MemoryItem {
  id: string;
  scope_type: "user" | "project" | "team";
  scope_id: string;
  category: string;
  content: string;
  lifecycle_policy: "permanent" | "review_90d";
  status: "active" | "expired" | "superseded" | "deleted";
  quality_score: number;
  review_due_at?: string | null;
  expired_at?: string | null;
  superseded_by?: string | null;
  created_at: string;
  updated_at: string;
  last_refreshed_at: string;
}

export interface MemoryAuditLog {
  id: string;
  memory_id: string;
  action: string;
  actor: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface SkillApproval {
  approval_key: string;
  skill_code: string;
  agent_code: string;
  status: "approved" | "rejected" | "revoked" | "pending";
  approved_by: string;
  reason: string;
  updated_at: string;
}

export interface SkillRecord {
  skill_code: string;
  name: string;
  description: string;
  version: string;
  execution_type: "prompt" | "code" | "builtin";
  permissions: string[];
  risk_level: string;
  input_schema: Record<string, unknown>;
  output_schema: Record<string, unknown>;
  dependencies: Record<string, unknown>;
  entrypoint: string;
  prompt_instructions: string;
  test_cases: Array<Record<string, unknown>>;
  enabled: boolean;
  approvals?: Record<string, string> | SkillApproval[];
  created_at: string;
  updated_at: string;
}

export interface MarketplaceCatalogItem {
  package_code: string;
  name: string;
  pack_type: string;
  version: string;
  author: string;
  description: string;
  manifest_sha256: string;
  installed: boolean;
}

export interface InstalledPackage {
  id: string;
  package_code: string;
  name: string;
  pack_type: string;
  version: string;
  source_type: string;
  source_url: string;
  author: string;
  manifest_sha256: string;
  signature_verified: boolean;
  local_verified: boolean;
  install_count: number;
  status: string;
  installed_resources: Array<Record<string, unknown>>;
  installed_at: string;
}

export interface McpTool {
  id: string;
  server_id: string;
  tool_name: string;
  description: string;
  input_schema: Record<string, unknown>;
  enabled: boolean;
  approval_status: "pending" | "approved" | "rejected";
  approved_by: string;
  updated_at: string;
}

export interface McpServer {
  id: string;
  name: string;
  transport: "stdio" | "http" | "builtin";
  command: string;
  args: string[];
  url: string;
  enabled: boolean;
  description: string;
  tool_count: number;
  tools: McpTool[];
  created_at: string;
}

export type LlmProtocol = "openai" | "anthropic";
export interface LlmProviders {
  default_provider: LlmProtocol;
  default_model: string;
  providers: Record<LlmProtocol, { host: string | null; key_configured: boolean }>;
}

export interface LlmPrompt {
  id: string;
  prompt_code: string;
  version: number;
  agent_code: string;
  system_prompt: string;
  user_template: string;
  is_active: boolean;
  notes: string;
  created_at: string;
}

export interface LlmAgentConfig {
  agent_code: string;
  primary_model: string;
  fallback_models: string[];
  temperature: number;
  max_tokens: number;
  ab_enabled: boolean;
  ab_variant_model: string;
  ab_traffic_ratio: number;
  prompt_code: string;
  updated_at: string;
}

export interface LlmTrace {
  id: string;
  task_id?: string | null;
  agent_code: string;
  prompt_code: string;
  prompt_version: number;
  model: string;
  requested_model: string;
  fallback_used: boolean;
  ab_variant: string;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  latency_ms: number;
  status: string;
  error?: string | null;
  created_at: string;
}

export interface BenchmarkRun {
  id: string;
  suite: string;
  collection: string;
  status: string;
  summary: Record<string, any>;
  details: Record<string, any>;
  created_at: string;
}
