from __future__ import annotations

import sqlite3
from typing import Any

from app.persistence.db import Database, from_json, get_db, new_id, to_json, utc_now_iso


class ArtifactStore:
    """Stores auditable task artifacts (reports, findings, handbooks, governance plans)."""

    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    def create(
        self,
        task_id: str,
        artifact_type: str,
        title: str,
        content: str,
        content_format: str = "markdown",
        project_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        *, conn: sqlite3.Connection | None = None,
    ) -> dict[str, Any]:
        aid = new_id("art")
        now = utc_now_iso()
        (conn or self.db).execute(
            """
            INSERT INTO harness_artifacts
                (id, task_id, project_id, artifact_type, title, content_format, content, metadata_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (aid, task_id, project_id, artifact_type, title, content_format, content, to_json(metadata or {}), now),
        )
        return {
            "id": aid,
            "task_id": task_id,
            "project_id": project_id,
            "artifact_type": artifact_type,
            "title": title,
            "content_format": content_format,
            "content": content,
            "metadata": metadata or {},
            "created_at": now,
        }

    def list_by_task(self, task_id: str) -> list[dict[str, Any]]:
        rows = self.db.fetchall(
            "SELECT * FROM harness_artifacts WHERE task_id = ? ORDER BY created_at ASC",
            (task_id,),
        )
        return [self._format(r) for r in rows]

    def list_by_project(self, project_id: str, limit: int = 30) -> list[dict[str, Any]]:
        rows = self.db.fetchall(
            "SELECT * FROM harness_artifacts WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
            (project_id, limit),
        )
        return [self._format(r) for r in rows]

    def _format(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "task_id": row["task_id"],
            "project_id": row["project_id"],
            "artifact_type": row["artifact_type"],
            "title": row["title"],
            "content_format": row["content_format"],
            "content": row["content"],
            "metadata": from_json(row["metadata_json"], {}),
            "created_at": row["created_at"],
        }
