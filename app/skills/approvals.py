from __future__ import annotations

from app.persistence.db import Database, from_json, get_db, to_json, utc_now_iso


class ApprovalService:
    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()

    @staticmethod
    def approval_key(skill_code: str, agent_code: str) -> str:
        return f"{skill_code}:{agent_code}"

    def is_approved(self, skill_code: str, agent_code: str) -> bool:
        row = self.db.fetchone(
            """
            SELECT status FROM skill_approvals
            WHERE approval_key = ? AND skill_code = ? AND agent_code = ?
            """,
            (self.approval_key(skill_code, agent_code), skill_code, agent_code),
        )
        return bool(row and row["status"] == "approved")

    def set_approval(
        self,
        skill_code: str,
        agent_code: str,
        status: str,
        approved_by: str = "admin",
        reason: str = "",
        permissions_snapshot: list[str] | None = None,
    ) -> dict:
        key = self.approval_key(skill_code, agent_code)
        now = utc_now_iso()
        self.db.execute(
            """
            INSERT INTO skill_approvals
                (approval_key, skill_code, agent_code, status, approved_by, reason,
                 permissions_snapshot_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(approval_key) DO UPDATE SET
                status = excluded.status,
                approved_by = excluded.approved_by,
                reason = excluded.reason,
                permissions_snapshot_json = excluded.permissions_snapshot_json,
                updated_at = excluded.updated_at
            """,
            (
                key,
                skill_code,
                agent_code,
                status,
                approved_by,
                reason,
                to_json(permissions_snapshot or []),
                now,
            ),
        )
        row = self.db.fetchone("SELECT * FROM skill_approvals WHERE approval_key = ?", (key,))
        return self._format(row) if row else {}

    def list_approvals(self, skill_code: str | None = None) -> list[dict]:
        if skill_code is None:
            rows = self.db.fetchall("SELECT * FROM skill_approvals ORDER BY skill_code, agent_code")
        else:
            rows = self.db.fetchall(
                "SELECT * FROM skill_approvals WHERE skill_code = ? ORDER BY agent_code",
                (skill_code,),
            )
        return [self._format(row) for row in rows]

    @staticmethod
    def _format(row: dict) -> dict:
        return {
            "approval_key": row["approval_key"],
            "skill_code": row["skill_code"],
            "agent_code": row["agent_code"],
            "status": row["status"],
            "approved_by": row["approved_by"],
            "reason": row["reason"],
            "permissions_snapshot": from_json(row["permissions_snapshot_json"], []),
            "updated_at": row["updated_at"],
        }
