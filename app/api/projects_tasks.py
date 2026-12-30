from __future__ import annotations

import asyncio
import json
import logging
from concurrent.futures import Future
from threading import BoundedSemaphore, Thread
from typing import Annotated, Any

from fastapi import APIRouter, Header, HTTPException, Query, Response
from fastapi.responses import StreamingResponse

from app.api.container import ServiceContainer, get_container
from app.schemas.models import (
    ApprovalDecisionRequest,
    CoachChatRequest,
    ProjectCreate,
    RetryNodeRequest,
    TaskStartRequest,
)

router = APIRouter(prefix="/api", tags=["system-projects-tasks"])
logger = logging.getLogger(__name__)
_background_slots = BoundedSemaphore(4)
_SSE_KEEPALIVE_SECONDS = 15


@router.get("/system/status")
def system_status() -> dict[str, Any]:
    return get_container().system_status()


# ---------- Projects ----------
@router.get("/projects")
def list_projects() -> list[dict[str, Any]]:
    return get_container().projects.list_all()


@router.post("/projects")
def create_project(req: ProjectCreate) -> dict[str, Any]:
    return get_container().projects.create(
        name=req.name,
        root_path=req.root_path,
        description=req.description,
        default_branch=req.default_branch,
    )


@router.delete("/projects/{project_id}")
def delete_project(project_id: str) -> dict[str, Any]:
    if not get_container().projects.delete(project_id):
        raise HTTPException(status_code=404, detail="Project not found")
    return {"deleted": True, "project_id": project_id}


@router.post("/projects/{project_id}/scan")
def scan_project(project_id: str) -> dict[str, Any]:
    c = get_container()
    proj = c.projects.get(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    try:
        return c.analyzer.analyze(proj["root_path"])
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------- Tasks & Business Workflows ----------
def _start_in_background(container: ServiceContainer, params: dict[str, Any]) -> dict[str, Any]:
    # Admission precedes task creation. The worker owns the same Harness lock
    # as a synchronous request, including while it publishes the initial record.
    slots = _background_slots
    if not slots.acquire(blocking=False):
        raise HTTPException(status_code=503, detail="后台任务已满，请稍后重试。", headers={"Retry-After": "2"})
    started: Future[dict[str, Any]] = Future()

    def run() -> None:
        try:
            container.orchestrator.start_task(**params, on_started=started.set_result)
        except Exception as exc:
            if not started.done():
                started.set_exception(exc)
            else:
                # Normal node failures are recorded by the orchestrator. If the
                # worker itself fails, recover any task left without its lock.
                logger.exception("Background task %s interrupted", started.result()["id"])
                container.harness.recover_interrupted()
        finally:
            slots.release()
            if not started.done():
                started.set_exception(RuntimeError("Task exited without publishing its initial record"))

    try:
        Thread(target=run, name="devstudio-task", daemon=False).start()
    except RuntimeError as exc:
        slots.release()
        raise HTTPException(status_code=503, detail="无法启动后台任务，请稍后重试。") from exc
    return started.result()


@router.post("/tasks", responses={202: {"description": "Background task started"}})
def start_task(req: TaskStartRequest, response: Response, background: bool = False) -> dict[str, Any]:
    c = get_container()
    try:
        repo_path = c.resolve_repo_path(req.project_id, req.repo_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    title = req.title or {
        "pr_review": "PR 变更风险审查",
        "onboarding": "项目入职与架构学习",
        "architecture_governance": "架构与技术债治理",
    }.get(req.workflow_type, "DevStudio Task")
    payload = {
        "diff_text": req.diff_text,
        "base_branch": req.base_branch,
        "target_branch": req.target_branch,
        "learning_goal": req.learning_goal,
        "experience_level": req.experience_level,
        "team_standards": req.team_standards,
        "focus_areas": req.focus_areas,
        **req.extra,
    }
    params = dict(
        workflow_type=req.workflow_type,
        title=title,
        repo_path=repo_path,
        actor=req.actor,
        project_id=req.project_id,
        collection=req.collection,
        memory_scope_type=req.memory_scope_type,
        memory_scope_id=req.memory_scope_id,
        require_approval=req.require_approval,
        input_payload=payload,
    )
    if background:
        response.status_code = 202
        return _start_in_background(c, params)
    return c.orchestrator.start_task(**params)


@router.get("/tasks")
def list_tasks(
    status: str | None = Query(default=None),
    workflow_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    summary: bool = Query(default=False),
    project_id: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    return get_container().harness.list_tasks(
        status=status, workflow_type=workflow_type, project_id=project_id, limit=limit, summary=summary
    )


@router.get("/tasks/page")
def task_page(
    status: str | None = None,
    workflow_type: str | None = None,
    project_id: str | None = None,
    q: str | None = None,
    anchor_id: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    return get_container().harness.task_page(
        status=status, workflow_type=workflow_type, project_id=project_id, q=q,
        anchor_id=anchor_id, limit=limit, offset=offset,
    )


@router.get("/tasks/{task_id}")
def get_task(task_id: str) -> dict[str, Any]:
    task = get_container().harness.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


@router.get("/tasks/{task_id}/events/stream")
def stream_task_events(
    task_id: str,
    last_event_id: Annotated[int, Header(alias="Last-Event-ID", ge=0, le=2**63 - 1)] = 0,
) -> StreamingResponse:
    harness = get_container().harness

    def read_batch(after: int) -> tuple[str, list[dict[str, Any]]]:
        # Pin status and the last sequence in one snapshot. An approval or
        # retry may resume the graph before the events are read.
        row = harness.db.fetchone(
            """SELECT status, (SELECT MAX(seq) FROM harness_events WHERE task_id = t.id) AS last_seq
               FROM harness_tasks t WHERE t.id = ?""",
            (task_id,),
        )
        if not row:
            return "", []
        if (row["last_seq"] or 0) <= after:
            return row["status"], []
        events = harness.events.list_events(task_id, after_seq=after)
        return row["status"], [event for event in events if event["seq"] <= row["last_seq"]]

    initial = read_batch(last_event_id)
    if not initial[0]:
        raise HTTPException(status_code=404, detail="Task not found")

    async def event_gen():
        last_seq = last_event_id
        status, events = initial
        now = asyncio.get_running_loop().time
        last_send = now()
        while status:
            for evt in events:
                last_seq = evt["seq"]
                yield f"id: {last_seq}\ndata: {json.dumps(evt, ensure_ascii=False)}\n\n"
                last_send = now()
            if status in {"completed", "failed", "rejected", "waiting_approval"}:
                yield f"event: status\ndata: {json.dumps({'status': status})}\n\n"
                return
            if now() - last_send >= _SSE_KEEPALIVE_SECONDS:
                yield ": keepalive\n\n"
                last_send = now()
            await asyncio.sleep(0.25)
            status, events = await asyncio.to_thread(read_batch, last_seq)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/tasks/{task_id}/approval")
def decide_task_approval(task_id: str, req: ApprovalDecisionRequest) -> dict[str, Any]:
    c = get_container()
    task = c.harness.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    # Pin legacy requests to the approval observed at entry, even if another
    # worker advances a multi-step workflow before we acquire the write lock.
    pending = next((a for a in task["approvals"] if a["status"] == "pending"), None)
    if not pending:
        raise HTTPException(status_code=400, detail=f"No pending approval found for task '{task_id}'")
    approval_id = req.approval_id if req.approval_id is not None else pending["id"]
    try:
        if task["workflow_type"] == "custom_workflow":
            run = c.workflows.resume_workflow_run(
                task_id=task_id,
                approval_id=approval_id,
                decision=req.decision,
                reviewer=req.reviewer,
                comment=req.comment,
            )
            return run.get("task") or c.harness.get_task(task_id) or {}
        return c.orchestrator.resume_after_approval(
            task_id=task_id,
            approval_id=approval_id,
            decision=req.decision,
            reviewer=req.reviewer,
            comment=req.comment,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/tasks/{task_id}/retry")
def retry_task(task_id: str, req: RetryNodeRequest) -> dict[str, Any]:
    c = get_container()
    try:
        return c.orchestrator.retry_task(task_id=task_id, node_name=req.node_name, actor=req.actor)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/approvals")
def list_approvals(
    status: str | None = Query(default=None),
    task_id: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    return get_container().harness.list_approvals(task_id=task_id, status=status)


@router.post("/coach/chat")
def coach_chat(req: CoachChatRequest) -> dict[str, Any]:
    c = get_container()
    try:
        repo_path = c.resolve_repo_path(req.project_id, req.repo_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return c.orchestrator.coach.ask(
        question=req.question,
        repo_path=repo_path,
        collection=req.collection,
        actor=req.actor,
        history=req.history,
        scope_type=req.memory_scope_type,
        scope_id=req.memory_scope_id,
    )
