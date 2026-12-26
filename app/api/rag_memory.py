from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query

from app.agents.memory_agent import CandidateAlreadyReviewed
from app.api.container import get_container
from app.schemas.models import (
    MemoryConfirmRequest,
    MemoryExtractRequest,
    MemoryUpdateRequest,
    RagGoldSetCreate,
    RagIngestRequest,
    RagQueryRequest,
)

router = APIRouter(prefix="/api", tags=["rag-memory"])


# ---------- RAG ----------
@router.get("/rag/collections")
def list_collections() -> list[dict[str, Any]]:
    return get_container().rag.list_collections()


@router.delete("/rag/collections/{collection}")
def delete_collection(collection: str) -> dict[str, Any]:
    deleted = get_container().rag.delete_collection(collection)
    return {"collection": collection, "deleted_documents": deleted}


@router.post("/rag/ingest")
def ingest_rag(req: RagIngestRequest) -> dict[str, Any]:
    c = get_container()
    results = []
    if req.directory_path:
        try:
            dir_res = c.rag.ingest_directory(
                collection=req.collection,
                directory_path=req.directory_path,
                allowed_principals=req.allowed_principals,
            )
            return {**dir_res, "mirror_pending": any(bool(item.get("mirror_pending")) for item in dir_res["results"])}
        except FileNotFoundError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    ingested = 0
    skipped = 0
    for doc in req.documents:
        res = c.rag.ingest_document(
            collection=req.collection,
            source_path=doc.source_path,
            content=doc.content,
            doc_type=doc.doc_type,
            allowed_principals=(
                req.allowed_principals if doc.allowed_principals is None else doc.allowed_principals
            ),
            metadata=doc.metadata,
        )
        results.append(res)
        if res.get("status") == "skipped":
            skipped += 1
        else:
            ingested += 1
    return {
        "collection": req.collection, "ingested": ingested, "skipped": skipped, "results": results,
        "mirror_pending": any(bool(item.get("mirror_pending")) for item in results),
    }


@router.get("/rag/documents")
def list_rag_documents(
    collection: str | None = Query(default=None),
    actor: str = Query(default="*"),
    principals: str | None = Query(default=None),
    include_history: bool = Query(default=False),
) -> list[dict[str, Any]]:
    p_list = [p.strip() for p in principals.split(",") if p.strip()] if principals else None
    return get_container().rag.list_documents(
        collection=collection,
        actor=actor,
        principals=p_list,
        include_history=include_history,
    )


@router.post("/rag/search")
def search_rag(req: RagQueryRequest) -> dict[str, Any]:
    return get_container().rag.search(
        collection=req.collection,
        query=req.query,
        top_k=req.top_k,
        actor=req.actor,
        principals=req.principals,
        use_rerank=req.use_rerank,
        include_expired_versions=req.include_expired_versions,
    )


@router.get("/rag/gold-sets")
def list_gold_sets(collection: str | None = Query(default=None)) -> list[dict[str, Any]]:
    return get_container().rag.list_gold_sets(collection=collection)


@router.post("/rag/gold-sets")
def create_gold_set(req: RagGoldSetCreate) -> dict[str, Any]:
    return get_container().rag.create_gold_set(
        name=req.name,
        collection=req.collection,
        query=req.query,
        expected_chunk_ids=req.expected_chunk_ids,
        expected_sources=req.expected_sources,
        expected_keywords=req.expected_keywords,
        notes=req.notes,
    )


@router.delete("/rag/gold-sets/{gold_id}")
def delete_gold_set(gold_id: str) -> dict[str, Any]:
    if not get_container().rag.delete_gold_set(gold_id):
        raise HTTPException(status_code=404, detail="Gold set not found")
    return {"deleted": True, "id": gold_id}


@router.post("/rag/gold-sets/load-default")
def load_default_gold_set(collection: str = Query(default="gold_chunking")) -> dict[str, Any]:
    return get_container().rag.load_default_gold_set(collection=collection)


# ---------- Controlled Long-Term Memory ----------
@router.post("/memory/extract")
def extract_memory_candidates(req: MemoryExtractRequest) -> list[dict[str, Any]]:
    return get_container().memory.extract_candidates(
        text=req.text,
        scope_type=req.scope_type,
        scope_id=req.scope_id,
        source_task_id=req.source_task_id,
        use_llm=req.use_llm,
    )


@router.get("/memory/candidates")
def list_memory_candidates(
    scope_type: str | None = Query(default=None),
    scope_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    return get_container().memory.list_candidates(scope_type=scope_type, scope_id=scope_id, status=status)


@router.post("/memory/candidates/{candidate_id}/review")
def review_memory_candidate(candidate_id: str, req: MemoryConfirmRequest) -> dict[str, Any]:
    try:
        return get_container().memory.review_candidate(
            candidate_id=candidate_id,
            action=req.action,
            reviewer=req.reviewer,
            override_content=req.override_content,
            override_category=req.override_category,
            replace_conflict=req.replace_conflict,
        )
    except CandidateAlreadyReviewed as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/memory/items")
def list_memories(
    scope_type: str | None = Query(default=None),
    scope_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    return get_container().memory.list_memories(scope_type=scope_type, scope_id=scope_id, status=status)


@router.post("/memory/items/{memory_id}/refresh")
def refresh_memory(memory_id: str, body: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
    actor = (body or {}).get("actor", "developer")
    try:
        return get_container().memory.refresh_memory(memory_id=memory_id, actor=actor)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/memory/items/{memory_id}")
def update_memory(memory_id: str, req: MemoryUpdateRequest) -> dict[str, Any]:
    try:
        return get_container().memory.update_memory(
            memory_id=memory_id,
            content=req.content,
            category=req.category,
            actor=req.actor,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/memory/items/{memory_id}")
def delete_memory(memory_id: str, actor: str = Query(default="developer")) -> dict[str, Any]:
    try:
        return get_container().memory.delete_memory(memory_id=memory_id, actor=actor)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/memory/expire-sweep")
def expire_sweep(body: dict[str, Any] | None = Body(default=None)) -> dict[str, Any]:
    as_of = (body or {}).get("as_of")
    try:
        return get_container().memory.run_expiry_sweep(as_of=as_of)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/memory/audit")
def memory_audit(
    memory_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[dict[str, Any]]:
    return get_container().memory.list_audit_logs(memory_id=memory_id, limit=limit)
