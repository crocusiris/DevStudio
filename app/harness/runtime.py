from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from filelock import FileLock, Timeout

from app.harness.artifacts import ArtifactStore
from app.harness.context import TaskContext
from app.harness.events import EventStore
from app.harness.policy import PolicyEngine
from app.persistence.db import Database, from_json, get_db, new_id, to_json, utc_now_iso


_TASK_SUMMARY_COLUMNS = (
    "id, project_id, workflow_type, title, actor, status, pending_node, error, created_at, updated_at, completed_at"
)


def _task_summary(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    return {**row, "input": {}, "context": {}, "state": {}, "checkpoint": {}}


def _task_filter(
    project_id: str | None, workflow_type: str | None, status: str | None = None, q: str | None = None,
) -> tuple[str, tuple[str, ...]]:
    clauses = []
    params = []
    if project_id is not None:
        # The default workspace has no project. Omit project_id to include all projects.
        clauses.append("COALESCE(t.project_id, '') = ?")
        params.append(project_id)
    if workflow_type:
        clauses.append("t.workflow_type = ?")
        params.append(workflow_type)
    if status:
        clauses.append("t.status = ?")
        params.append(status)
    query = (q or "").strip()
    if query:
        # instr treats '%' and '_' literally, including in task IDs.
        clauses.append(
            "(instr(lower(t.title), lower(?)) OR instr(lower(t.id), lower(?)) OR instr(lower(t.actor), lower(?)))"
        )
        params.extend((query, query, query))
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where, tuple(params)


class _ExecutionLock:
    def __init__(self, db_path: Path, task_id: str) -> None:
        key = hashlib.sha256(task_id.encode()).hexdigest()[:32]
        self._guard = FileLock(f"{db_path}.execution.lock", timeout=30)
        self._lock = FileLock(f"{db_path}.{key}.lock", timeout=0)

    @property
    def lock_file(self) -> str:
        return self._lock.lock_file

    def acquire(self) -> None:
        self._guard.acquire()
        try:
            self._lock.acquire()
        except Exception:
            self._guard.release()
            raise
        self._guard.release()

    def release(self) -> None:
        self._guard.acquire()
        try:
            self._lock.release()
            Path(self.lock_file).unlink(missing_ok=True)
        finally:
            self._guard.release()

    def __enter__(self) -> _ExecutionLock:
        self.acquire()
        return self

    def __exit__(self, *_args: Any) -> None:
        self.release()

    @staticmethod
    def cleanup_idle(db_path: Path) -> None:
        with FileLock(f"{db_path}.execution.lock", timeout=30):
            for path in db_path.parent.glob(f"{db_path.name}.*.lock"):
                suffix = path.name[len(db_path.name) + 1:-len(".lock")]
                if len(suffix) != 32 or any(char not in "0123456789abcdef" for char in suffix):
                    continue
                lock = FileLock(str(path), timeout=0)
                try:
                    lock.acquire()
                except Timeout:
                    continue
                lock.release()
                path.unlink(missing_ok=True)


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

    def _execution_lock(self, task_id: str) -> _ExecutionLock:
        return _ExecutionLock(self.db.db_path.resolve(), task_id)

    @contextmanager
    def execution(self, task_id: str | None = None) -> Iterator[str]:
        """Hold an OS lock from before inserting/claiming a task until the graph exits."""
        if task_id is None:
            task_id = new_id("tsk")
        lock = self._execution_lock(task_id)
        try:
            lock.acquire()
        except Timeout as exc:
            raise ValueError("Task execution is already in progress") from exc
        try:
            yield task_id
        finally:
            lock.release()

    def recover_interrupted(self) -> None:
        # A live worker owns its lock even if a new worker starts mid-request.
        for row in self.db.fetchall("SELECT id FROM harness_tasks WHERE status = 'running'"):
            try:
                with self._execution_lock(row["id"]):
                    self._recover_task(row["id"])
            except Timeout:
                continue
        _ExecutionLock.cleanup_idle(self.db.db_path.resolve())

    def _recover_task(self, task_id: str) -> None:
        with self.db.transaction(immediate=True) as conn:
            task = conn.execute(
                "SELECT * FROM harness_tasks WHERE id = ? AND status = 'running'", (task_id,)
            ).fetchone()
            if not task:
                return
            last = conn.execute(
                """SELECT node_name, event_type FROM harness_events WHERE task_id = ?
                   AND event_type IN ('node_entered', 'task_resumed', 'node_retried')
                   ORDER BY seq DESC LIMIT 1""", (task_id,)
            ).fetchone()
            state = from_json(task["state_json"], {})
            node = last["node_name"] if last else "planner"
            if task["workflow_type"] == "custom_workflow":
                node = "workflow_runner"
            elif last and last["event_type"] == "task_resumed":
                node = "reporter"
            elif state.get("next_role"):
                # A crash between two graph nodes must resume the saved handoff.
                node = state["next_role"]
            if not state:
                # The worker may have died in the planner before the first checkpoint.
                state = from_json(task["context_json"], {})
                state.update(input_payload=from_json(task["input_json"], {}), completed_nodes=[])
            now = utc_now_iso()
            error = "Execution interrupted before completion"
            conn.execute(
                """UPDATE harness_tasks SET status = 'failed', state_json = ?, pending_node = ?,
                   error = ?, updated_at = ?, completed_at = ? WHERE id = ?""",
                (to_json(state), node, error, now, now, task_id),
            )
            conn.execute(
                "UPDATE workflow_runs SET status = 'failed', completed_at = ? WHERE task_id = ?",
                (now, task_id),
            )
            self.events.append_in_transaction(
                conn, task_id, "task_failed", node_name=node, payload={"error": error, "interrupted": True}
            )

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
        *, task_id: str | None = None,
    ) -> tuple[dict[str, Any], TaskContext]:
        task_id = task_id or new_id("tsk")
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

    def _save_checkpoint_in_transaction(
        self,
        conn: sqlite3.Connection,
        task_id: str,
        node_name: str,
        state: dict[str, Any],
        next_nodes: list[str] | None,
        extra: dict[str, Any] | None,
    ) -> dict[str, Any]:
        checkpoint = {
            "node_name": node_name,
            "next_nodes": next_nodes or [],
            "state": state,
            "extra": extra or {},
            "saved_at": utc_now_iso(),
        }
        conn.execute(
            "UPDATE harness_tasks SET checkpoint_json = ?, state_json = ?, updated_at = ? WHERE id = ?",
            (to_json(checkpoint), to_json(state), utc_now_iso(), task_id),
        )
        self.events.append_in_transaction(
            conn,
            task_id,
            "checkpoint_saved",
            node_name=node_name,
            payload={"next_nodes": next_nodes or []},
        )
        return checkpoint

    def save_checkpoint(
        self,
        task_id: str,
        node_name: str,
        state: dict[str, Any],
        next_nodes: list[str] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self.db.transaction(immediate=True) as conn:
            return self._save_checkpoint_in_transaction(conn, task_id, node_name, state, next_nodes, extra)

    def record_node_completion(
        self,
        task_id: str,
        node_name: str,
        state: dict[str, Any],
        payload: dict[str, Any],
        next_nodes: list[str] | None = None,
        *,
        agent_message: dict[str, Any] | None = None,
        agent_tool: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self.db.transaction(immediate=True) as conn:
            # Publish only handoffs that have a durable checkpoint.
            if agent_message:
                self.events.append_in_transaction(conn, task_id, "agent_message", node_name=node_name, payload=agent_message)
            if agent_tool:
                self.events.append_in_transaction(conn, task_id, "agent_tool", node_name=node_name, payload=agent_tool)
            self.events.append_in_transaction(conn, task_id, "node_completed", node_name=node_name, payload=payload)
            return self._save_checkpoint_in_transaction(conn, task_id, node_name, state, next_nodes, None)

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
        with self.db.transaction(immediate=True) as conn:
            self._save_checkpoint_in_transaction(conn, task_id, node_name, state, next_nodes, None)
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
            conn.execute("UPDATE workflow_runs SET status = 'waiting_approval' WHERE task_id = ?", (task_id,))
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
            conn.execute(
                "UPDATE workflow_runs SET status = ?, completed_at = ? WHERE task_id = ?",
                ("running" if approved else "rejected", None if approved else now, task_id),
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

    def begin_retry(self, task_id: str, node_name: str, state: dict[str, Any], actor: str) -> None:
        # Persist the rewound state before a retry can fail or the worker can exit.
        with self.db.transaction(immediate=True) as conn:
            # Handoffs and tools always form a prefix of the preceding attempt.
            # Streaming clients can rewind that prefix without losing the audit log.
            retained = len(state.get("messages", [])) + len(state.get("tool_results", []))
            self.events.append_in_transaction(
                conn, task_id, "node_retried", node_name=node_name, actor=actor,
                payload={"retried_node": node_name, "retained_records": retained},
            )
            self._save_checkpoint_in_transaction(conn, task_id, node_name, state, [node_name], None)
            conn.execute(
                """UPDATE harness_tasks SET status = 'running', pending_node = NULL, error = NULL,
                   completed_at = NULL WHERE id = ?""", (task_id,),
            )

    def complete_task(self, task_id: str, state: dict[str, Any]) -> None:
        with self.db.transaction(immediate=True) as conn:
            self.complete_in_transaction(conn, task_id, state)

    def complete_in_transaction(
        self, conn: sqlite3.Connection, task_id: str, state: dict[str, Any],
    ) -> None:
        now = utc_now_iso()
        conn.execute(
            """UPDATE harness_tasks SET state_json = ?, status = 'completed', pending_node = NULL,
               error = NULL, updated_at = ?, completed_at = ? WHERE id = ?""",
            (to_json(state), now, now, task_id),
        )
        self.events.append_in_transaction(
            conn, task_id, "task_completed", node_name="harness", payload={"summary_keys": sorted(state)}
        )

    def fail_task(self, task_id: str, state: dict[str, Any], error: str, node_name: str = "harness") -> None:
        with self.db.transaction(immediate=True) as conn:
            self._save_checkpoint_in_transaction(conn, task_id, node_name, state, None, None)
            now = utc_now_iso()
            conn.execute(
                """UPDATE harness_tasks SET status = 'failed', pending_node = ?, error = ?,
                   updated_at = ?, completed_at = ? WHERE id = ?""",
                (node_name, error, now, now, task_id),
            )
            self.events.append_in_transaction(
                conn, task_id, "task_failed", node_name=node_name, payload={"error": error}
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
        project_id: str | None = None,
    ) -> list[dict[str, Any]]:
        where, params = _task_filter(project_id, workflow_type, status)
        columns = _TASK_SUMMARY_COLUMNS if summary else "*"
        rows = self.db.fetchall(
            f"SELECT {columns} FROM harness_tasks t {where} ORDER BY created_at DESC, id DESC LIMIT ?",
            (*params, limit),
        )
        if summary:
            return [_task_summary(row) for row in rows]
        return [self._format_task(r, include_relations=False) for r in rows]

    def task_page(
        self,
        *,
        status: str | None = None,
        workflow_type: str | None = None,
        project_id: str | None = None,
        q: str | None = None,
        anchor_id: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict[str, Any]:
        where, params = _task_filter(project_id, workflow_type, status, q)
        tasks = f"FROM harness_tasks t {where}"
        # Pending approvals stay visible across task status tabs.
        scope, scope_params = _task_filter(project_id, workflow_type, q=q)
        approvals = (
            "FROM harness_approvals a JOIN harness_tasks t ON t.id = a.task_id "
            f"AND a.status = 'pending' {scope}"
        )
        with self.db.transaction() as conn:
            # sqlite3 does not implicitly start a transaction for SELECTs.
            conn.execute("BEGIN")
            total = conn.execute(f"SELECT COUNT(*) {tasks}", params).fetchone()[0]
            if anchor_id:
                filtered = f"{tasks} AND" if where else f"{tasks} WHERE"
                anchor = conn.execute(
                    f"SELECT t.created_at {filtered} t.id = ?", (*params, anchor_id)
                ).fetchone()
                if anchor:
                    newer = conn.execute(
                        f"SELECT COUNT(*) {filtered} (t.created_at, t.id) > (?, ?)",
                        (*params, anchor["created_at"], anchor_id),
                    ).fetchone()[0]
                    offset = newer // limit * limit
            if offset >= total:
                offset = max(total - 1, 0) // limit * limit
            rows = conn.execute(
                f"SELECT {_TASK_SUMMARY_COLUMNS} {tasks} ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
            pending_count = conn.execute(f"SELECT COUNT(*) {approvals}", scope_params).fetchone()[0]
            pending = conn.execute(
                f"SELECT a.id, a.task_id, a.node_name, a.reason, t.title, t.project_id {approvals} "
                "ORDER BY a.created_at DESC, a.id DESC LIMIT 4",
                scope_params,
            ).fetchall()
        return {
            "items": [_task_summary(row) for row in rows],
            "offset": offset,
            "limit": limit,
            "total": total,
            "pending_count": pending_count,
            "pending": [dict(row) for row in pending],
        }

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
