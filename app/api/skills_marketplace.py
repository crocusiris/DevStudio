from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.api.container import get_container
from app.schemas.models import (
    MarketplaceInstallRequest,
    MarketplacePreviewRequest,
    SandboxProbeRequest,
    SkillApprovalRequest,
    SkillInvokeRequest,
    SkillRollbackRequest,
)

router = APIRouter(prefix="/api", tags=["skills-marketplace"])


# ---------- Skills ----------
@router.get("/skills")
def list_skills() -> list[dict[str, Any]]:
    return get_container().skills.list_skills()


@router.get("/skills/sandbox-status")
def sandbox_status() -> dict[str, Any]:
    return get_container().skills.sandbox.get_sandbox_status()


@router.post("/skills/sandbox-probe")
def sandbox_probe(req: SandboxProbeRequest) -> dict[str, Any]:
    return get_container().skills.sandbox.probe_docker_sandbox(run_self_test=req.run_self_test)


@router.get("/skills/executions/logs")
def list_skill_executions(
    skill_code: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[dict[str, Any]]:
    return get_container().skills.list_executions(skill_code=skill_code, limit=limit)


@router.get("/skills/{skill_code}")
def get_skill(skill_code: str) -> dict[str, Any]:
    sk = get_container().skills.get_skill(skill_code)
    if not sk:
        raise HTTPException(status_code=404, detail=f"Skill '{skill_code}' not found")
    return sk


@router.get("/skills/{skill_code}/versions")
def list_skill_versions(skill_code: str) -> list[dict[str, Any]]:
    return get_container().skills.list_versions(skill_code)


@router.get("/skills/{skill_code}/diff")
def diff_skill_versions(
    skill_code: str,
    from_version: str = Query(...),
    to_version: str = Query(...),
) -> dict[str, Any]:
    try:
        return get_container().skills.diff_versions(skill_code, from_version, to_version)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/skills/{skill_code}/rollback")
def rollback_skill(skill_code: str, req: SkillRollbackRequest) -> dict[str, Any]:
    try:
        return get_container().skills.rollback_skill(skill_code, req.version, reason=req.reason)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/skills/{skill_code}/dependencies")
def check_skill_dependencies(skill_code: str) -> dict[str, Any]:
    try:
        return get_container().skills.check_dependencies(skill_code)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/skills/{skill_code}/approvals")
def list_skill_approvals(skill_code: str) -> list[dict[str, Any]]:
    return get_container().skills.approvals.list_approvals(skill_code=skill_code)


@router.post("/skills/{skill_code}/approvals")
def set_skill_approval(skill_code: str, req: SkillApprovalRequest) -> dict[str, Any]:
    c = get_container()
    sk = c.skills.get_skill(skill_code)
    if not sk:
        raise HTTPException(status_code=404, detail=f"Skill '{skill_code}' not found")
    return c.skills.approvals.set_approval(
        skill_code=skill_code,
        agent_code=req.agent_code,
        status=req.status,
        approved_by=req.approved_by,
        reason=req.reason,
        permissions_snapshot=sk.get("permissions", []),
    )


@router.post("/skills/{skill_code}/invoke")
def invoke_skill(skill_code: str, req: SkillInvokeRequest) -> dict[str, Any]:
    try:
        return get_container().skills.invoke_skill(
            skill_code=skill_code,
            agent_code=req.agent_code,
            inputs=req.inputs,
            task_id=req.task_id,
            sandbox_override=req.sandbox_override,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/skills/{skill_code}/tests")
def run_skill_tests(skill_code: str) -> dict[str, Any]:
    try:
        return get_container().skills.run_test_cases(skill_code)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ---------- Marketplace ----------
@router.get("/marketplace/catalog")
def marketplace_catalog() -> list[dict[str, Any]]:
    return get_container().marketplace.list_catalog()


@router.get("/marketplace/installed")
def marketplace_installed() -> list[dict[str, Any]]:
    return get_container().marketplace.list_installed()


@router.post("/marketplace/preview")
def marketplace_preview(req: MarketplacePreviewRequest) -> dict[str, Any]:
    try:
        return get_container().marketplace.preview_package(req.source_type, req.source)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/marketplace/install")
def marketplace_install(req: MarketplaceInstallRequest) -> dict[str, Any]:
    try:
        return get_container().marketplace.install_package(
            source_type=req.source_type,
            source=req.source,
            auto_approve_console=req.auto_approve_console,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/marketplace/packages/{package_code}")
def marketplace_uninstall(package_code: str) -> dict[str, Any]:
    try:
        return get_container().marketplace.uninstall_package(package_code)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
