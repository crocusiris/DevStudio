from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from app.harness.runtime import HarnessRuntime
from app.persistence.db import Database


@pytest.mark.parametrize("decisions", [("approved", "approved"), ("approved", "rejected")])
def test_only_one_worker_can_claim_a_decision(tmp_path: Path, decisions: tuple[str, str]) -> None:
    workers = [HarnessRuntime(Database(tmp_path / "tasks.db")) for _ in decisions]
    harness = workers[0]
    task, _ = harness.create_task("pr_review", "review")
    tid = task["id"]
    pending = harness.request_approval(tid, "gate", "review", {})
    start = Barrier(len(workers))

    def decide(i: int) -> str | None:
        start.wait(timeout=10)
        try:
            return workers[i].decide_approval(tid, decisions[i], approval_id=pending["id"])["decision"]
        except ValueError as exc:
            assert "No pending approval" in str(exc)
            return None

    with ThreadPoolExecutor(max_workers=len(workers)) as pool:
        winners = [value for value in pool.map(decide, range(len(workers))) if value]
    assert len(winners) == 1
    saved = harness.get_task(tid)
    assert saved["approvals"][0]["status"] == saved["state"]["approval_status"] == winners[0]
    if winners[0] == "approved":
        assert saved["status"] == "running"
        expected = ["approval_granted", "task_resumed"]
    else:
        assert saved["status"] == "rejected"
        expected = ["approval_rejected", "task_rejected"]
    assert [e["event_type"] for e in saved["events"]][-3:] == ["approval_requested", *expected]


def test_stale_approval_and_failed_audit_leave_gate_pending(tmp_path: Path) -> None:
    harness = HarnessRuntime(Database(tmp_path / "tasks.db"))
    task, _ = harness.create_task("custom_workflow", "review")
    tid = task["id"]
    first = harness.request_approval(tid, "first", "review", {})
    harness.decide_approval(tid, "approved", approval_id=first["id"])
    harness.request_approval(tid, "second", "review", {})
    before = harness.get_task(tid)
    with pytest.raises(ValueError, match="No pending approval"):
        harness.decide_approval(tid, "approved", approval_id=first["id"])
    harness.db.execute(
        """CREATE TRIGGER fail_resume BEFORE INSERT ON harness_events
           WHEN NEW.event_type = 'task_resumed'
           BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END"""
    )
    with pytest.raises(sqlite3.IntegrityError, match="audit unavailable"):
        harness.decide_approval(tid, "approved")
    assert harness.get_task(tid) == before


def test_legacy_event_repair_and_concurrent_appends(tmp_path: Path) -> None:
    db = Database(tmp_path / "tasks.db")
    harness = HarnessRuntime(db)
    task, _ = harness.create_task("pr_review", "review")
    tid = task["id"]
    harness.events.append(tid, "second")
    harness.events.append(tid, "third")
    db.execute("DROP INDEX uq_harness_event_seq")
    db.execute("UPDATE harness_events SET seq = 1 WHERE task_id = ? AND seq = 2", (tid,))
    workers = [HarnessRuntime(Database(db.db_path)) for _ in range(4)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda worker: worker.events.append(tid, "parallel"), workers))
    events = harness.events.list_events(tid)
    assert [e["event_type"] for e in events[:3]] == ["task_started", "second", "third"]
    assert [e["seq"] for e in events] == list(range(1, 8))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE harness_events SET seq = 1 WHERE task_id = ? AND seq = 2", (tid,))
