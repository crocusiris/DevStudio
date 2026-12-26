from __future__ import annotations

import sqlite3
from typing import Any

from app.persistence.db import Database, from_json, get_db, new_id, to_json, utc_now_iso


class EventStore:
    """Append-only structured execution event timeline for Harness Runtime tasks."""

    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def append(
        self,
        task_id: str,
        event_type: str,
        node_name: str = "",
        actor: str = "system",
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self.db.transaction(immediate=True) as conn:
            return self.append_in_transaction(conn, task_id, event_type, node_name, actor, payload)

    @staticmethod
    def append_in_transaction(
        conn: sqlite3.Connection,
        task_id: str,
        event_type: str,
        node_name: str = "",
        actor: str = "system",
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Allocate a sequence while the caller holds the SQLite write lock."""
        row = conn.execute(
            "SELECT COALESCE(MAX(seq), 0) AS max_seq FROM harness_events WHERE task_id = ?",
            (task_id,),
        ).fetchone()
        seq = int(row["max_seq"]) + 1 if row else 1
        eid = new_id("evt")
        now = utc_now_iso()
        conn.execute(
            """
            INSERT INTO harness_events (id, task_id, seq, event_type, node_name, actor, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (eid, task_id, seq, event_type, node_name, actor, to_json(payload or {}), now),
        )
        return {
            "id": eid,
            "task_id": task_id,
            "seq": seq,
            "event_type": event_type,
            "node_name": node_name,
            "actor": actor,
            "payload": payload or {},
            "created_at": now,
        }

    def list_events(self, task_id: str, after_seq: int = 0) -> list[dict[str, Any]]:
        rows = self.db.fetchall(
            "SELECT * FROM harness_events WHERE task_id = ? AND seq > ? ORDER BY seq ASC",
            (task_id, after_seq),
        )
        return [
            {
                "id": r["id"],
                "task_id": r["task_id"],
                "seq": int(r["seq"]),
                "event_type": r["event_type"],
                "node_name": r["node_name"],
                "actor": r["actor"],
                "payload": from_json(r["payload_json"], {}),
                "created_at": r["created_at"],
            }
            for r in rows
        ]
