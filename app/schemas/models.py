from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


# ---------- Projects ----------
class ProjectCreate(BaseModel):
    name: str = Field(pattern=r"\S")
    root_path: str = Field(pattern=r"\S")
    description: str = ""
    default_branch: str = "main"


class ProjectRecord(BaseModel):
    id: str
    name: str
    root_path: str
    description: str = ""
    default_branch: str = "main"
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str
    updated_at: str


# ---------- Harness & Tasks ----------
WorkflowType = Literal["pr_review", "onboarding", "architecture_governance"]
TaskStatus = Literal["pending", "running", "waiting_approval", "completed", "failed", "rejected"]


class TaskStartRequest(BaseModel):
    project_id: str | None = None
    repo_path: str | None = None
    workflow_type: WorkflowType
    title: str = ""
    actor: str = "developer"
    collection: str = "default"
    memory_scope_type: Literal["user", "project", "team"] = "project"
    memory_scope_id: str = "default"
    require_approval: bool = False
    # PR review fields
    diff_text: str = ""
    base_branch: str = "main"
    target_branch: str = "HEAD"
    # Onboarding fields
    learning_goal: str = "Understand system architecture and core workflows"
    experience_level: Literal["junior", "mid", "senior"] = "mid"
    # Architecture governance fields
    team_standards: list[str] = Field(default_factory=list)
    focus_areas: list[str] = Field(default_factory=list)
    # Extra custom parameters
    extra: dict[str, Any] = Field(default_factory=dict)


class ApprovalDecisionRequest(BaseModel):
    approval_id: str | None = None
    decision: Literal["approved", "rejected"]
    reviewer: str = "tech-lead"
    comment: str = ""


class RetryNodeRequest(BaseModel):
    node_name: str | None = None
    actor: str = "developer"


# ---------- RAG ----------
class RagIngestItem(BaseModel):
    source_path: str
    content: str
    doc_type: str | None = None
    allowed_principals: list[str] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class RagIngestRequest(BaseModel):
    collection: str = "default"
    documents: list[RagIngestItem] = Field(default_factory=list)
    directory_path: str | None = None
    allowed_principals: list[str] = Field(default_factory=lambda: ["*"])


class RagQueryRequest(BaseModel):
    collection: str = "default"
    query: str
    top_k: int = Field(default=5, gt=0)
    actor: str = "*"
    principals: list[str] | None = None
    use_rerank: bool | None = None
    include_expired_versions: bool = False


class RagGoldSetCreate(BaseModel):
    name: str
    collection: str = "default"
    query: str
    expected_chunk_ids: list[str] = Field(default_factory=list)
    expected_sources: list[str] = Field(default_factory=list)
    expected_keywords: list[str] = Field(default_factory=list)
    notes: str = ""


# ---------- Memory ----------
MemoryScope = Literal["user", "project", "team"]
MemoryCategory = Literal["stable_rule", "architecture_decision", "preference", "convention"]


class MemoryExtractRequest(BaseModel):
    text: str
    scope_type: MemoryScope = "project"
    scope_id: str = "default"
    source_task_id: str | None = None
    use_llm: bool = False


class MemoryConfirmRequest(BaseModel):
    reviewer: str = "developer"
    action: Literal["confirm", "reject"] = "confirm"
    override_content: str | None = None
    override_category: MemoryCategory | None = None
    replace_conflict: bool = True


class MemoryUpdateRequest(BaseModel):
    content: str | None = None
    category: MemoryCategory | None = None
    actor: str = "developer"


# ---------- LLM Governance ----------
class PromptCreateRequest(BaseModel):
    prompt_code: str
    agent_code: str
    system_prompt: str
    user_template: str = "{{input}}"
    notes: str = ""


class ModelTestRequest(BaseModel):
    model: str = Field(pattern=r"\S", max_length=256)


class AgentModelConfigUpdate(BaseModel):
    primary_model: str = Field(pattern=r"\S")
    fallback_models: list[str] = Field(default_factory=list)
    temperature: float = 0.2
    max_tokens: int = 2048
    ab_enabled: bool = False
    ab_variant_model: str = ""
    ab_traffic_ratio: float = 0.0
    prompt_code: str = ""


# ---------- Skills ----------
SkillExecutionType = Literal["prompt", "code", "builtin"]
SkillPermission = Literal["safe", "project-read", "llm", "workflow-write", "network", "filesystem"]


class SkillApprovalRequest(BaseModel):
    agent_code: str  # e.g., "skill_console" or "workflow_runner"
    status: Literal["approved", "rejected", "revoked"] = "approved"
    approved_by: str = "admin"
    reason: str = ""


class SkillInvokeRequest(BaseModel):
    agent_code: str = "skill_console"
    inputs: dict[str, Any] = Field(default_factory=dict)
    task_id: str | None = None
    sandbox_override: Literal["local", "docker"] | None = None


class SandboxProbeRequest(BaseModel):
    run_self_test: bool = False


class SkillRollbackRequest(BaseModel):
    version: str
    reason: str = "manual rollback"


# ---------- Marketplace ----------
class MarketplacePreviewRequest(BaseModel):
    source_type: Literal["builtin", "local", "url", "github", "skill_md"] = "builtin"
    source: str  # package_code, local path, URL, github:owner/repo, or raw SKILL.md content/path


class MarketplaceInstallRequest(BaseModel):
    source_type: Literal["builtin", "local", "url", "github", "skill_md"] = "builtin"
    source: str
    auto_approve_console: bool = False


# ---------- Visual Workflow ----------
class WorkflowNode(BaseModel):
    id: str
    type: Literal[
        "start",
        "agent",
        "skill",
        "rag_query",
        "mcp_tool",
        "condition",
        "human_approval",
        "parallel",
        "end",
    ]
    label: str
    position: dict[str, float] = Field(default_factory=lambda: {"x": 0.0, "y": 0.0})
    config: dict[str, Any] = Field(default_factory=dict)
    input_mapping: dict[str, str] = Field(default_factory=dict)
    output_mapping: dict[str, str] = Field(default_factory=dict)


class WorkflowEdge(BaseModel):
    id: str
    source: str
    target: str
    condition: str | None = None
    label: str = ""


class WorkflowDefinition(BaseModel):
    nodes: list[WorkflowNode]
    edges: list[WorkflowEdge]
    metadata: dict[str, Any] = Field(default_factory=dict)


class WorkflowCreateRequest(BaseModel):
    name: str
    description: str = ""
    definition: WorkflowDefinition


class WorkflowExecuteRequest(BaseModel):
    inputs: dict[str, Any] = Field(default_factory=dict)
    actor: str = "developer"
    project_id: str | None = None
    repo_path: str | None = None


# ---------- MCP ----------
class McpServerCreate(BaseModel):
    name: str
    transport: Literal["stdio", "http", "builtin"] = "stdio"
    command: str = ""
    args: list[str] = Field(default_factory=list)
    url: str = ""
    env: dict[str, str] = Field(default_factory=dict)
    description: str = ""
    enabled: bool = True


class McpToolApprovalRequest(BaseModel):
    approval_status: Literal["approved", "rejected", "pending"]
    approved_by: str = "admin"


class McpToolInvokeRequest(BaseModel):
    arguments: dict[str, Any] = Field(default_factory=dict)
    agent_code: str = "mcp_console"


# ---------- Learning Coach ----------
class CoachChatRequest(BaseModel):
    project_id: str | None = None
    repo_path: str | None = None
    question: str
    collection: str = "default"
    actor: str = "developer"
    memory_scope_type: Literal["user", "project", "team"] = "project"
    memory_scope_id: str = "default"
    history: list[dict[str, str]] = Field(default_factory=list)


# ---------- Benchmark ----------
class BenchmarkRunRequest(BaseModel):
    suite: Literal["rag", "llm", "workflow", "mcp", "multi_agent", "all"] = "rag"
    collection: str = "default"
    top_k: int = Field(default=3, gt=0)
    gold_set_ids: list[str] | None = None
