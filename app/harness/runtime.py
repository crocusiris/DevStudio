from __future__ import annotations

from typing import Any

from app.harness.artifacts import ArtifactStore
from app.harness.context import TaskContext
from app.harness.events import EventStore
from app.harness.policy import PolicyEngine
from app.persistence.db import Database, from_json, get_db, new_id, to_json, utc_now_iso


class HarnessRuntime:
    """
    Unified runtime governance controller for DevStudio tasks & visual workflows:
    - Task context & persistent state
    - Append-only event timeline
    - Artifact persistence
    - Policy gate evaluation
    - Node-level human approval, checkpoint persistence, resume, and retry
    """

    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()
        self.events = EventStore(self.db)
        self.artifacts = ArtifactStore(self.db)
        self.policy = PolicyEngine()

    def create_task(
        self,
        workflow_type: str,
        title: str,
        actor: str = "developer",
        project_id: str | None = None,
        repo_path: str = ".",
        collection: str = "default",
        memory_scope_type: str = "project",
        memory_scope_id: str = "default",
        require_approval: bool = False,
        input_payload: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], TaskContext]:
        task_id = new_id("tsk")
        now = utc_now_iso()
        ctx = TaskContext(
            task_id=task_id,
            workflow_type=workflow_type,
            title=title or f"{workflow_type} run",
            actor=actor,
            project_id=project_id,
            repo_path=repo_path,
            collection=collection,
            memory_scope_type=memory_scope_type,
            memory_scope_id=memory_scope_id,
            require_approval=require_approval,
            principals=["*", actor],
        )
        self.db.execute(
            """
            INSERT INTO harness_tasks
                (id, project_id, workflow_type, title, actor, status, input_json, context_json,
                 state_json, checkpoint_json, pending_node, error, created_at, updated_at, completed_at)
            VALUES (?, ?, ?, ?, ?, 'running', ?, ?, '{}', '{}', NULL, NULL, ?, ?, NULL)
            """,
            (
                task_id,
                project_id,
                workflow_type,
                ctx.title,
                actor,
                to_json(input_payload or {}),
                to_json(ctx.to_dict()),
                now,
                now,
            ),
        )
        self.events.append(
            task_id,
            "task_started",
            node_name="harness",
            actor=actor,
            payload={"workflow_type": workflow_type, "title": ctx.title, "require_approval": require_approval},
        )
        return self.get_task(task_id) or {}, ctx

    def update_state(
        self,
        task_id: str,
        state: dict[str, Any],
        status: str | None = None,
        pending_node: str | None = None,
        error: str | None = None,
    ) -> None:
        now = utc_now_iso()
        completed_at = now if status in {"completed", "failed", "rejected"} else None
        if status is not None:
            self.db.execute(
                """
                UPDATE harness_tasks
                SET state_json = ?, status = ?, pending_node = ?, error = ?, updated_at = ?,
                    completed_at = COALESCE(?, completed_at)
                WHERE id = ?
                """,
                (to_json(state), status, pending_node, error, now, completed_at, task_id),
            )
        else:
            self.db.execute(
                "UPDATE harness_tasks SET state_json = ?, updated_at = ? WHERE id = ?",
                (to_json(state), now, task_id),
            )

    def save_checkpoint(
        self,
        task_id: str,
        node_name: str,
        state: dict[str, Any],
        next_nodes: list[str] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        checkpoint = {
            "node_name": node_name,
            "next_nodes": next_nodes or [],
            "state": state,
            "extra": extra or {},
            "saved_at": utc_now_iso(),
        }
        self.db.execute(
            "UPDATE harness_tasks SET checkpoint_json = ?, state_json = ?, updated_at = ? WHERE id = ?",
            (to_json(checkpoint), to_json(state), utc_now_iso(), task_id),
        )
        self.events.append(
            task_id,
            "checkpoint_saved",
            node_name=node_name,
            payload={"next_nodes": next_nodes or []},
        )
        return checkpoint

    def request_approval(
        self,
        task_id: str,
        node_name: str,
        reason: str,
        state: dict[str, Any],
        requested_payload: dict[str, Any] | None = None,
        next_nodes: list[str] | None = None,
    ) -> dict[str, Any]:
        approval_id = new_id("apr")
        now = utc_now_iso()
        self.save_checkpoint(task_id, node_name=node_name, state=state, next_nodes=next_nodes)
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO harness_approvals
                    (id, task_id, node_name, status, reason, requested_payload_json, created_at)
                VALUES (?, ?, ?, 'pending', ?, ?, ?)
                """,
                (approval_id, task_id, node_name, reason, to_json(requested_payload or {}), now),
            )
            conn.execute(
                """UPDATE harness_tasks SET status = 'waiting_approval', pending_node = ?,
                   error = NULL, updated_at = ? WHERE id = ?""",
                (node_name, now, task_id),
            )
            self.events.append_in_transaction(
                conn, task_id, "approval_requested", node_name=node_name,
                payload={"approval_id": approval_id, "reason": reason},
            )
        return {
            "id": approval_id,
            "task_id": task_id,
            "node_name": node_name,
            "status": "pending",
            "reason": reason,
            "requested_payload": requested_payload or {},
            "created_at": now,
        }

    def decide_approval(
        self,
        task_id: str,
        decision: str,
        reviewer: str = "tech-lead",
        comment: str = "",
        approval_id: str | None = None,
    ) -> dict[str, Any]:
        if decision not in {"approved", "rejected"}:
            raise ValueError("Invalid approval decision")
        # Serialize the claim across worker processes. Both audit events and
        # the state transition must commit before the winner resumes the graph.
        with self.db.transaction(immediate=True) as conn:
            pending = conn.execute(
                """
                SELECT a.id, a.node_name, t.state_json
                FROM harness_approvals a JOIN harness_tasks t ON t.id = a.task_id
                WHERE a.task_id = ? AND a.status = 'pending'
                    AND t.status = 'waiting_approval' AND t.pending_node = a.node_name
                ORDER BY a.created_at DESC LIMIT 1
                """,
                (task_id,),
            ).fetchone()
            if not pending or (approval_id is not None and pending["id"] != approval_id):
                raise ValueError(f"No pending approval found for task '{task_id}'")
            now = utc_now_iso()
            claimed = conn.execute(
                """
                UPDATE harness_approvals SET status = ?, reviewer = ?, comment = ?, decided_at = ?
                WHERE id = ? AND status = 'pending'
                """,
                (decision, reviewer, comment, now, pending["id"]),
            )
            if claimed.rowcount != 1:
                raise ValueError(f"No pending approval found for task '{task_id}'")
            approved = decision == "approved"
            state = from_json(pending["state_json"], {})
            state.update(approval_status=decision, approval_comment=comment, approval_reviewer=reviewer)
            conn.execute(
                """
                UPDATE harness_tasks SET state_json = ?, status = ?, pending_node = NULL,
                    error = NULL, updated_at = ?, completed_at = ? WHERE id = ?
                """,
                (to_json(state), "running" if approved else "rejected", now, None if approved else now, task_id),
            )
            self.events.append_in_transaction(
                conn, task_id, "approval_granted" if approved else "approval_rejected",
                node_name=pending["node_name"], actor=reviewer,
                payload={"approval_id": pending["id"], "comment": comment},
            )
            self.events.append_in_transaction(
                conn, task_id, "task_resumed" if approved else "task_rejected",
                node_name=pending["node_name"], actor=reviewer,
                payload={"from_checkpoint": pending["node_name"]} if approved else {"comment": comment},
            )
        return {
            "approval_id": pending["id"],
            "task_id": task_id,
            "node_name": pending["node_name"],
            "decision": decision,
            "reviewer": reviewer,
            "comment": comment,
            "decided_at": now,
        }

    def record_retry(self, task_id: str, node_name: str, actor: str = "developer") -> None:
        self.events.append(
            task_id,
            "node_retried",
            node_name=node_name,
            actor=actor,
            payload={"retried_node": node_name},
        )

    def complete_task(self, task_id: str, state: dict[str, Any]) -> None:
        self.update_state(task_id, state=state, status="completed", pending_node=None, error=None)
        self.events.append(
            task_id,
            "task_completed",
            node_name="harness",
            payload={"summary_keys": sorted(state.keys())},
        )

    def fail_task(self, task_id: str, state: dict[str, Any], error: str, node_name: str = "harness") -> None:
        self.save_checkpoint(task_id, node_name=node_name, state=state)
        self.update_state(task_id, state=state, status="failed", pending_node=node_name, error=error)
        self.events.append(
            task_id,
            "task_failed",
            node_name=node_name,
            payload={"error": error},
        )

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        row = self.db.fetchone("SELECT * FROM harness_tasks WHERE id = ?", (task_id,))
        if not row:
            return None
        return self._format_task(row, include_relations=True)

    def list_tasks(
        self,
        status: str | None = None,
        workflow_type: str | None = None,
        limit: int = 50,
        summary: bool = False,
    ) -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if status:
            clauses.append("status = ?")
            params.append(status)
        if workflow_type:
            clauses.append("workflow_type = ?")
            params.append(workflow_type)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        columns = (
            "id, project_id, workflow_type, title, actor, status, pending_node, error, created_at, updated_at, completed_at"
            if summary
            else "*"
        )
        rows = self.db.fetchall(
            f"SELECT {columns} FROM harness_tasks {where} ORDER BY created_at DESC LIMIT ?",
            tuple(params),
        )
        if summary:
            return [
                {
                    "id": row["id"],
                    "project_id": row["project_id"],
                    "workflow_type": row["workflow_type"],
                    "title": row["title"],
                    "actor": row["actor"],
                    "status": row["status"],
                    "input": {},
                    "context": {},
                    "state": {},
                    "checkpoint": {},
                    "pending_node": row["pending_node"],
                    "error": row["error"],
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                    "completed_at": row["completed_at"],
                }
                for row in rows
            ]
        return [self._format_task(r, include_relations=False) for r in rows]

    def list_approvals(self, task_id: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if task_id:
            clauses.append("task_id = ?")
            params.append(task_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.db.fetchall(
            f"SELECT * FROM harness_approvals {where} ORDER BY created_at DESC",
            tuple(params),
        )
        return [
            {
                "id": r["id"],
                "task_id": r["task_id"],
                "node_name": r["node_name"],
                "status": r["status"],
                "reason": r["reason"],
                "requested_payload": from_json(r["requested_payload_json"], {}),
                "reviewer": r["reviewer"],
                "comment": r["comment"],
                "created_at": r["created_at"],
                "decided_at": r["decided_at"],
            }
            for r in rows
        ]

    def _format_task(self, row: dict[str, Any], include_relations: bool = False) -> dict[str, Any]:
        item: dict[str, Any] = {
            "id": row["id"],
            "project_id": row["project_id"],
            "workflow_type": row["workflow_type"],
            "title": row["title"],
            "actor": row["actor"],
            "status": row["status"],
            "input": from_json(row["input_json"], {}),
            "context": from_json(row["context_json"], {}),
            "state": from_json(row["state_json"], {}),
            "checkpoint": from_json(row["checkpoint_json"], {}),
            "pending_node": row["pending_node"],
            "error": row["error"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "completed_at": row["completed_at"],
        }
        if include_relations:
            item["events"] = self.events.list_events(row["id"])
            item["artifacts"] = self.artifacts.list_by_task(row["id"])
            item["approvals"] = self.list_approvals(task_id=row["id"])
        return item
