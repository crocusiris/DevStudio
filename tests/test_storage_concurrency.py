from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from app.agents.memory_agent import CandidateAlreadyReviewed, MemoryService
from app.persistence.db import Database
from app.providers.rag import RagService


def test_document_versions_are_unique_across_workers(tmp_path: Path) -> None:
    path = tmp_path / "versions.db"
    workers = [RagService(Database(path)) for _ in range(6)]
    barrier = Barrier(len(workers))
    with ThreadPoolExecutor(len(workers)) as pool:
        for version in range(1, 4):
            def ingest(service):
                barrier.wait(timeout=10)
                return service.ingest_document("batch", "notes.txt", f"v{version}")

            results = list(pool.map(ingest, workers))
            assert len([r for r in results if r["status"] == "ingested"]) == 1
            assert {r["version"] for r in results} == {version}
    db = workers[0].db
    db.execute("DROP INDEX uq_rag_document_version")
    db.execute("UPDATE rag_documents SET version = 1")
    rows = Database(path).fetchall("SELECT version, is_current FROM rag_documents ORDER BY version")
    assert [(r["version"], r["is_current"]) for r in rows] == [(1, 0), (2, 0), (3, 1)]


def test_candidate_claim_rolls_back_duplicate_rag_and_expiry_validates_dates(tmp_path: Path) -> None:
    dbs = [Database(tmp_path / "memory.db") for _ in range(2)]
    services = [MemoryService(db, rag_service=RagService(db)) for db in dbs]
    cid = services[0].extract_candidates("I prefer concise reports.")[0]["id"]
    barrier = Barrier(2)

    def confirm(service):
        barrier.wait(timeout=10)
        try:
            return service.review_candidate(cid)["memory"]
        except CandidateAlreadyReviewed:
            return None

    with ThreadPoolExecutor(2) as pool:
        memories = [m for m in pool.map(confirm, services) if m]
    assert len(memories) == 1
    assert dbs[0].fetchone("SELECT COUNT(*) AS n FROM rag_documents")["n"] == 1
    service = services[0]
    with pytest.raises(CandidateAlreadyReviewed):
        service.review_candidate(cid, action="reject")
    for value in ("invalid", "2025-01-01", "2050-10-10T10:00:00", "", 123):
        with pytest.raises(ValueError, match="timezone"):
            service.run_expiry_sweep(value)
    assert service.get_memory(memories[0]["id"])["status"] == "active"
    assert service.run_expiry_sweep("2099-01-01T08:00:00+08:00")["cutoff"] == "2099-01-01T00:00:00+00:00"
