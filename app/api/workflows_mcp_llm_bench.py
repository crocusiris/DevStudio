from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.api.container import get_container
from app.providers.llm_protocols import provider_status
from app.schemas.models import (
    AgentModelConfigUpdate,
    BenchmarkRunRequest,
    McpServerCreate,
    McpToolApprovalRequest,
    McpToolInvokeRequest,
    ModelTestRequest,
    PromptCreateRequest,
    WorkflowCreateRequest,
    WorkflowDefinition,
    WorkflowExecuteRequest,
)

router = APIRouter(prefix="/api", tags=["workflows-mcp-llm-benchmark"])


# ---------- Visual Workflows ----------
@router.get("/workflows")
def list_workflows() -> list[dict[str, Any]]:
    return get_container().workflows.list_workflows()


@router.post("/workflows")
def create_workflow(req: WorkflowCreateRequest) -> dict[str, Any]:
    return get_container().workflows.create_workflow(
        name=req.name,
        description=req.description,
        definition=req.definition.model_dump(),
    )


@router.post("/workflows/validate")
def validate_workflow(definition: WorkflowDefinition) -> dict[str, Any]:
    return get_container().workflows.validate_definition(definition.model_dump())


@router.get("/workflows/{workflow_id}")
def get_workflow(workflow_id: str) -> dict[str, Any]:
    wf = get_container().workflows.get_workflow(workflow_id)
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return wf


@router.put("/workflows/{workflow_id}")
def update_workflow(workflow_id: str, req: WorkflowCreateRequest) -> dict[str, Any]:
    try:
        return get_container().workflows.update_workflow(
            workflow_id=workflow_id,
            name=req.name,
            description=req.description,
            definition=req.definition.model_dump(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/workflows/{workflow_id}")
def delete_workflow(workflow_id: str) -> dict[str, Any]:
    if not get_container().workflows.delete_workflow(workflow_id):
        raise HTTPException(status_code=404, detail="Workflow not found")
    return {"deleted": True, "workflow_id": workflow_id}


@router.post("/workflows/{workflow_id}/execute")
def execute_workflow(workflow_id: str, req: WorkflowExecuteRequest) -> dict[str, Any]:
    c = get_container()
    try:
        repo_path = c.resolve_repo_path(req.project_id, req.repo_path)
        return c.workflows.execute_workflow(
            workflow_id=workflow_id,
            inputs=req.inputs,
            actor=req.actor,
            project_id=req.project_id,
            repo_path=repo_path,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/workflow-runs")
def list_workflow_runs(
    workflow_id: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=200),
) -> list[dict[str, Any]]:
    return get_container().workflows.list_runs(workflow_id=workflow_id, limit=limit)


# ---------- MCP ----------
@router.get("/mcp/servers")
def list_mcp_servers() -> list[dict[str, Any]]:
    return get_container().mcp.list_servers()


@router.post("/mcp/servers")
def create_mcp_server(req: McpServerCreate) -> dict[str, Any]:
    return get_container().mcp.register_server(
        name=req.name,
        transport=req.transport,
        command=req.command,
        args=req.args,
        url=req.url,
        env=req.env,
        description=req.description,
        enabled=req.enabled,
    )


@router.patch("/mcp/servers/{server_id}/toggle")
def toggle_mcp_server(server_id: str, enabled: bool = Query(...)) -> dict[str, Any]:
    try:
        return get_container().mcp.toggle_server(server_id, enabled)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/mcp/servers/{server_id}")
def delete_mcp_server(server_id: str) -> dict[str, Any]:
    if not get_container().mcp.delete_server(server_id):
        raise HTTPException(status_code=404, detail="MCP server not found")
    return {"deleted": True, "server_id": server_id}


@router.post("/mcp/servers/{server_id}/discover")
def discover_mcp_tools(server_id: str) -> list[dict[str, Any]]:
    try:
        return get_container().mcp.discover_tools(server_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/mcp/tools")
def list_mcp_tools(server_id: str | None = Query(default=None)) -> list[dict[str, Any]]:
    return get_container().mcp.list_tools(server_id=server_id)


@router.post("/mcp/tools/{tool_id}/approve")
def approve_mcp_tool(tool_id: str, req: McpToolApprovalRequest) -> dict[str, Any]:
    try:
        return get_container().mcp.approve_tool(tool_id, req.approval_status, req.approved_by)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/mcp/tools/{tool_id}/toggle")
def toggle_mcp_tool(tool_id: str, enabled: bool = Query(...)) -> dict[str, Any]:
    try:
        return get_container().mcp.toggle_tool(tool_id, enabled)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/mcp/servers/{server_id}/tools/{tool_name}/invoke")
def invoke_mcp_tool(server_id: str, tool_name: str, req: McpToolInvokeRequest) -> dict[str, Any]:
    try:
        return get_container().mcp.invoke_tool(
            server_id_or_name=server_id,
            tool_name=tool_name,
            arguments=req.arguments,
            agent_code=req.agent_code,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/mcp/logs")
def list_mcp_logs(
    server_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[dict[str, Any]]:
    return get_container().mcp.list_logs(server_id=server_id, limit=limit)


# ---------- LLM Observability & Governance ----------
@router.get("/llm/providers")
def llm_providers() -> dict[str, Any]:
    return provider_status(get_container().settings)


@router.post("/llm/test")
def test_llm_model(req: ModelTestRequest) -> dict[str, Any]:
    try:
        return get_container().llm.test_model(req.model.strip())
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/llm/prompts")
def list_llm_prompts(agent_code: str | None = Query(default=None)) -> list[dict[str, Any]]:
    return get_container().llm.list_prompts(agent_code=agent_code)


@router.post("/llm/prompts")
def create_llm_prompt(req: PromptCreateRequest) -> dict[str, Any]:
    return get_container().llm.create_prompt_version(
        prompt_code=req.prompt_code,
        agent_code=req.agent_code,
        system_prompt=req.system_prompt,
        user_template=req.user_template,
        notes=req.notes,
    )


@router.post("/llm/prompts/{prompt_code}/activate/{version}")
def activate_llm_prompt(prompt_code: str, version: int) -> dict[str, Any]:
    try:
        return get_container().llm.activate_prompt_version(prompt_code, version)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/llm/configs")
def list_llm_configs() -> list[dict[str, Any]]:
    return get_container().llm.list_agent_configs()


@router.put("/llm/configs/{agent_code}")
def update_llm_config(agent_code: str, req: AgentModelConfigUpdate) -> dict[str, Any]:
    return get_container().llm.update_agent_config(
        agent_code=agent_code,
        primary_model=req.primary_model,
        fallback_models=req.fallback_models,
        temperature=req.temperature,
        max_tokens=req.max_tokens,
        ab_enabled=req.ab_enabled,
        ab_variant_model=req.ab_variant_model,
        ab_traffic_ratio=req.ab_traffic_ratio,
        prompt_code=req.prompt_code,
    )


@router.get("/llm/traces")
def list_llm_traces(
    agent_code: str | None = Query(default=None),
    task_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[dict[str, Any]]:
    return get_container().llm.list_traces(agent_code=agent_code, task_id=task_id, limit=limit)


@router.get("/llm/summary")
def llm_summary() -> dict[str, Any]:
    return get_container().llm.get_observability_summary()


# ---------- Benchmark ----------
@router.post("/benchmarks/run")
def run_benchmark(req: BenchmarkRunRequest) -> dict[str, Any]:
    return get_container().benchmarks.run(
        suite=req.suite,
        collection=req.collection,
        top_k=req.top_k,
        gold_set_ids=req.gold_set_ids,
    )


@router.get("/benchmarks/runs")
def list_benchmark_runs(
    suite: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=200),
) -> list[dict[str, Any]]:
    return get_container().benchmarks.list_runs(suite=suite, limit=limit)
