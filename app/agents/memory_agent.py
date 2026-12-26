from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from app.config import get_settings
from app.persistence.db import Database, from_json, get_db, new_id, to_json, utc_now_iso
from app.providers.llm import LLMProvider


STABLE_CATEGORIES = {"stable_rule", "architecture_decision"}
REVIEW_CATEGORIES = {"preference", "convention"}

RULE_MARKERS = [
    "must",
    "never",
    "always",
    "forbidden",
    "require",
    "architecture decision",
    "adr",
    "必须",
    "禁止",
    "规范",
    "架构决策",
    "强制",
    "原则",
]
PREF_MARKERS = [
    "prefer",
    "like to",
    "default to",
    "favorite",
    "style",
    "convention",
    "偏好",
    "习惯",
    "倾向",
    "默认使用",
    "风格",
]


def _tokenize(text: str) -> set[str]:
    return set(re.findall(r"[a-zA-Z0-9_]{2,}|[\u4e00-\u9fff]{1,2}", text.lower()))


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / max(1, len(a | b))


class CandidateAlreadyReviewed(ValueError):
    """A competing reviewer has already committed a decision."""


class MemoryService:
    """
    Controlled Long-Term Memory lifecycle manager:
    - Rule / LLM candidate extraction
    - Quality scoring & conflict detection
    - Human confirmation -> promotion to active memory + governed RAG collection
    - Scope permission isolation (user / project / team)
    - Decay / forgetting policy: stable rules permanent; preferences enter 90-day review
      and transition to `expired` (excluded from retrieval while retaining audit history;
      user can refresh, update, or delete).
    """

    def __init__(
        self,
        db: Database | None = None,
        llm_provider: LLMProvider | None = None,
        rag_service: Any | None = None,
    ) -> None:
        self.db = db or get_db()
        self.llm = llm_provider or LLMProvider(self.db)
        self.rag = rag_service
        self.settings = get_settings()

    def attach_rag(self, rag_service: Any) -> None:
        self.rag = rag_service

    def _scope_collection(self, scope_type: str, scope_id: str) -> str:
        return f"memory_{scope_type}_{scope_id}"

    def _scope_principals(self, scope_type: str, scope_id: str) -> list[str]:
        return [f"{scope_type}:{scope_id}", "admin"]

    def _audit(
        self, memory_id: str, action: str, actor: str = "system", details: dict[str, Any] | None = None,
        *, conn: sqlite3.Connection | None = None,
    ) -> None:
        (conn or self.db).execute(
            """
            INSERT INTO memory_audit_logs (id, memory_id, action, actor, details_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (new_id("mal"), memory_id, action, actor, to_json(details or {}), utc_now_iso()),
        )

    # ---------- Candidate Extraction & Conflict Detection ----------
    def extract_candidates(
        self,
        text: str,
        scope_type: str = "project",
        scope_id: str = "default",
        source_task_id: str | None = None,
        use_llm: bool = False,
    ) -> list[dict[str, Any]]:
        raw_items: list[dict[str, Any]] = []
        extractor = "rule"

        if use_llm:
            extractor = "llm"
            try:
                res = self.llm.complete("memory", text, task_id=source_task_id)
                parsed = json.loads(res["content"])
                if isinstance(parsed, list):
                    for item in parsed:
                        if isinstance(item, dict) and item.get("content"):
                            raw_items.append(
                                {
                                    "category": item.get("category", "preference"),
                                    "content": str(item["content"]).strip(),
                                    "quality_score": float(item.get("quality_score", 0.78)),
                                }
                            )
            except Exception:
                extractor = "rule"

        if not raw_items:
            raw_items = self._extract_by_rules(text)

        active_memories = self.list_memories(scope_type=scope_type, scope_id=scope_id, status="active")
        created: list[dict[str, Any]] = []
        now = utc_now_iso()

        for item in raw_items:
            content = item["content"]
            category = item["category"]
            if category not in (STABLE_CATEGORIES | REVIEW_CATEGORIES):
                category = "preference"
            quality = self._score_quality(content, category)
            conflict = self._detect_conflict(content, active_memories)

            cid = new_id("mcd")
            self.db.execute(
                """
                INSERT INTO memory_candidates
                    (id, scope_type, scope_id, category, content, source_task_id, extractor,
                     quality_score, conflict_memory_id, conflict_summary, status, metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', '{}', ?)
                """,
                (
                    cid,
                    scope_type,
                    scope_id,
                    category,
                    content,
                    source_task_id,
                    extractor,
                    quality,
                    conflict["memory_id"] if conflict else None,
                    conflict["summary"] if conflict else "",
                    now,
                ),
            )
            created.append(self.get_candidate(cid) or {})

        return created

    def _extract_by_rules(self, text: str) -> list[dict[str, Any]]:
        segments = [
            s.strip(" -*\t")
            for s in re.split(r"[\n;。！？]+", text)
            if len(s.strip(" -*\t")) >= 8
        ]
        extracted: list[dict[str, Any]] = []
        seen: set[str] = set()
        for seg in segments:
            low = seg.lower()
            if seg in seen:
                continue
            if any(m in low for m in RULE_MARKERS):
                cat = "architecture_decision" if any(k in low for k in ["架构", "adr", "architecture", "layer", "postgres", "sqlite", "docker"]) else "stable_rule"
                extracted.append({"category": cat, "content": seg})
                seen.add(seg)
            elif any(m in low for m in PREF_MARKERS):
                cat = "convention" if any(k in low for k in ["convention", "naming", "命名", "格式"]) else "preference"
                extracted.append({"category": cat, "content": seg})
                seen.add(seg)
        return extracted

    def _score_quality(self, content: str, category: str) -> float:
        score = 0.55
        if len(content) >= 24:
            score += 0.15
        if len(content) <= 260:
            score += 0.10
        if category in STABLE_CATEGORIES:
            score += 0.10
        if re.search(r"[A-Za-z0-9_/`]+", content):
            score += 0.05
        return round(min(0.99, score), 2)

    def _detect_conflict(self, new_content: str, active_memories: list[dict[str, Any]]) -> dict[str, str] | None:
        new_toks = _tokenize(new_content)
        neg_words = {"never", "not", "avoid", "disable", "禁止", "不要", "不"}
        new_has_neg = bool(new_toks & neg_words)

        best: tuple[float, dict[str, Any]] | None = None
        for mem in active_memories:
            old_toks = _tokenize(mem["content"])
            sim = _jaccard(new_toks, old_toks)
            old_has_neg = bool(old_toks & neg_words)
            # Detect either near-duplicate/replacement or opposite polarity on overlapping subject
            if sim >= 0.35 or (sim >= 0.2 and new_has_neg != old_has_neg):
                if best is None or sim > best[0]:
                    best = (sim, mem)
        if not best:
            return None
        sim, mem = best
        return {
            "memory_id": mem["id"],
            "summary": f"Overlaps with active memory '{mem['id']}' (similarity={sim:.2f}): {mem['content'][:90]}",
        }

    def get_candidate(self, candidate_id: str) -> dict[str, Any] | None:
        row = self.db.fetchone("SELECT * FROM memory_candidates WHERE id = ?", (candidate_id,))
        if not row:
            return None
        return {
            "id": row["id"],
            "scope_type": row["scope_type"],
            "scope_id": row["scope_id"],
            "category": row["category"],
            "content": row["content"],
            "source_task_id": row["source_task_id"],
            "extractor": row["extractor"],
            "quality_score": float(row["quality_score"]),
            "conflict_memory_id": row["conflict_memory_id"],
            "conflict_summary": row["conflict_summary"],
            "status": row["status"],
            "metadata": from_json(row["metadata_json"], {}),
            "created_at": row["created_at"],
            "reviewed_at": row["reviewed_at"],
            "reviewed_by": row["reviewed_by"],
        }

    def list_candidates(
        self,
        scope_type: str | None = None,
        scope_id: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses, params = [], []
        if scope_type:
            clauses.append("scope_type = ?")
            params.append(scope_type)
        if scope_id:
            clauses.append("scope_id = ?")
            params.append(scope_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.db.fetchall(
            f"SELECT * FROM memory_candidates {where} ORDER BY created_at DESC",
            tuple(params),
        )
        return [self.get_candidate(r["id"]) or {} for r in rows]

    # ---------- Human Confirmation & Promotion to RAG ----------
    def review_candidate(
        self,
        candidate_id: str,
        action: str = "confirm",
        reviewer: str = "developer",
        override_content: str | None = None,
        override_category: str | None = None,
        replace_conflict: bool = True,
    ) -> dict[str, Any]:
        cand = self.get_candidate(candidate_id)
        if not cand:
            raise ValueError(f"Memory candidate '{candidate_id}' not found")
        now = utc_now_iso()

        if action not in {"reject", "confirm"}:
            raise ValueError("Unsupported review action")
        if cand["status"] != "pending":
            raise CandidateAlreadyReviewed("Memory candidate already reviewed")

        def decide(conn: sqlite3.Connection, status: str) -> None:
            updated = conn.execute(
                """UPDATE memory_candidates SET status = ?, reviewed_at = ?, reviewed_by = ?
                   WHERE id = ? AND status = 'pending'""",
                (status, now, reviewer, candidate_id),
            )
            if not updated.rowcount:
                raise CandidateAlreadyReviewed("Memory candidate already reviewed")

        if action == "reject":
            with self.db.transaction(immediate=True) as conn:
                decide(conn, "rejected")
            return {"candidate": self.get_candidate(candidate_id), "memory": None}

        final_content = (override_content or cand["content"]).strip()
        final_category = override_category or cand["category"]
        lifecycle = "permanent" if final_category in STABLE_CATEGORIES else "review_90d"
        review_due_at = (
            None
            if lifecycle == "permanent"
            else (datetime.now(timezone.utc) + timedelta(days=self.settings.memory_review_days)).isoformat()
        )

        mem_id = new_id("mem")

        # The candidate, memory, index and audit are one SQLite commit. If two
        # reviewers race, the losing transaction also rolls back its RAG rows.
        def promote(conn: sqlite3.Connection, rag_doc_id: str | None) -> None:
            decide(conn, "confirmed")
            conn.execute(
                """
                INSERT INTO memories
                    (id, scope_type, scope_id, category, content, lifecycle_policy, status,
                     quality_score, review_due_at, expired_at, superseded_by, rag_document_id,
                     metadata_json, created_at, updated_at, last_refreshed_at)
                VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?, NULL, NULL, ?, ?, ?, ?, ?)
                """,
                (
                    mem_id,
                    cand["scope_type"],
                    cand["scope_id"],
                    final_category,
                    final_content,
                    lifecycle,
                    cand["quality_score"],
                    review_due_at,
                    rag_doc_id,
                    to_json({"source_candidate_id": candidate_id, "confirmed_by": reviewer}),
                    now,
                    now,
                    now,
                ),
            )
            self._audit(
                mem_id,
                "confirmed",
                actor=reviewer, conn=conn,
                details={"candidate_id": candidate_id, "lifecycle_policy": lifecycle, "review_due_at": review_due_at},
            )

        self._sync_memory_to_rag(
            mem_id=mem_id,
            scope_type=cand["scope_type"],
            scope_id=cand["scope_id"],
            category=final_category,
            content=final_content,
            lifecycle_policy=lifecycle,
            on_indexed=promote,
        )

        # Supersede conflicting memory if configured
        if replace_conflict and cand.get("conflict_memory_id"):
            old_id = cand["conflict_memory_id"]
            if self._deactivate_memory(old_id, "superseded", now, superseded_by=mem_id):
                self._audit(old_id, "superseded", actor=reviewer, details={"superseded_by": mem_id})

        return {"candidate": self.get_candidate(candidate_id), "memory": self.get_memory(mem_id)}

    def _sync_memory_to_rag(
        self,
        mem_id: str,
        scope_type: str,
        scope_id: str,
        category: str,
        content: str,
        lifecycle_policy: str,
        on_indexed: Callable[[sqlite3.Connection, str | None], None] | None = None,
    ) -> str | None:
        if self.rag is None:
            if on_indexed is not None:
                with self.db.transaction(immediate=True) as conn:
                    on_indexed(conn, None)
            return None
        res = self.rag.ingest_document(
            on_indexed=on_indexed,
            collection=self._scope_collection(scope_type, scope_id),
            source_path=f"memory://{scope_type}/{scope_id}/{mem_id}.md",
            content=f"# Memory ({category} | {lifecycle_policy})\n\n{content}\n",
            doc_type="markdown",
            allowed_principals=self._scope_principals(scope_type, scope_id),
            metadata={"memory_id": mem_id, "scope_type": scope_type, "scope_id": scope_id, "category": category},
        )
        return res.get("document_id")

    def _deactivate_memory(
        self, mem_id: str, status: str, now: str, *, superseded_by: str | None = None,
    ) -> bool:
        # Publish the lifecycle change and SQLite visibility together. Never
        # hold SQLite's write lock during a network call to the vector mirror.
        with self.db.transaction(immediate=True) as conn:
            row = conn.execute(
                "SELECT status, rag_document_id, review_due_at FROM memories WHERE id = ?", (mem_id,)
            ).fetchone()
            if not row or (status != "deleted" and row["status"] != "active"):
                return False
            if status == "expired" and (not row["review_due_at"] or row["review_due_at"] > now):
                return False
            conn.execute(
                """UPDATE memories SET status = ?, updated_at = ?,
                   expired_at = CASE WHEN ? = 'expired' THEN ? ELSE expired_at END,
                   superseded_by = COALESCE(?, superseded_by) WHERE id = ?""",
                (status, now, status, now, superseded_by, mem_id),
            )
            doc_id = row["rag_document_id"]
            if doc_id:
                conn.execute(
                    "UPDATE rag_documents SET is_current = 0, valid_to = ? WHERE id = ? AND is_current = 1",
                    (now, doc_id),
                )
                conn.execute("UPDATE rag_chunks SET is_current = 0 WHERE document_id = ?", (doc_id,))

        if doc_id and self.rag is not None:
            self.rag.deactivate_mirror_documents([doc_id])
        return True

    # ---------- 90-Day Decay / Expiry, Refresh, Update, Delete ----------
    def run_expiry_sweep(self, as_of: str | None = None, actor: str = "lifecycle_scheduler") -> dict[str, Any]:
        """Expire review_90d preferences past review_due_at; remove from retrieval while keeping audit trail."""
        if as_of is None:
            cutoff = utc_now_iso()
        else:
            try:
                instant = datetime.fromisoformat(as_of)
                if instant.tzinfo is None:
                    raise ValueError("Missing timezone")
                cutoff = instant.astimezone(timezone.utc).isoformat()
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError("as_of must be an ISO 8601 timestamp with a timezone") from exc
        rows = self.db.fetchall(
            """
            SELECT id, scope_type, scope_id, review_due_at
            FROM memories
            WHERE status = 'active'
              AND lifecycle_policy = 'review_90d'
              AND review_due_at IS NOT NULL
              AND review_due_at <= ?
            """,
            (cutoff,),
        )
        expired_ids: list[str] = []
        for r in rows:
            mid = r["id"]
            if not self._deactivate_memory(mid, "expired", cutoff):
                continue
            self._audit(mid, "expired", actor=actor, details={"review_due_at": r["review_due_at"], "expired_at": cutoff})
            expired_ids.append(mid)
        return {"cutoff": cutoff, "expired_count": len(expired_ids), "expired_ids": expired_ids}

    def refresh_memory(self, memory_id: str, actor: str = "developer") -> dict[str, Any]:
        mem = self.get_memory(memory_id)
        if not mem:
            raise ValueError(f"Memory '{memory_id}' not found")
        if mem["status"] == "deleted":
            raise ValueError("Cannot refresh a deleted memory")
        now = utc_now_iso()
        new_due = (
            None
            if mem["lifecycle_policy"] == "permanent"
            else (datetime.now(timezone.utc) + timedelta(days=self.settings.memory_review_days)).isoformat()
        )
        rag_doc_id = self._sync_memory_to_rag(
            mem_id=memory_id,
            scope_type=mem["scope_type"],
            scope_id=mem["scope_id"],
            category=mem["category"],
            content=mem["content"],
            lifecycle_policy=mem["lifecycle_policy"],
        )
        self.db.execute(
            """
            UPDATE memories
            SET status = 'active', expired_at = NULL, review_due_at = ?, last_refreshed_at = ?,
                updated_at = ?, rag_document_id = COALESCE(?, rag_document_id)
            WHERE id = ?
            """,
            (new_due, now, now, rag_doc_id, memory_id),
        )
        self._audit(memory_id, "refreshed", actor=actor, details={"new_review_due_at": new_due})
        return self.get_memory(memory_id) or {}

    def update_memory(
        self,
        memory_id: str,
        content: str | None = None,
        category: str | None = None,
        actor: str = "developer",
    ) -> dict[str, Any]:
        mem = self.get_memory(memory_id)
        if not mem:
            raise ValueError(f"Memory '{memory_id}' not found")
        if mem["status"] == "deleted":
            raise ValueError("Cannot update a deleted memory")
        new_content = (content if content is not None else mem["content"]).strip()
        new_category = category or mem["category"]
        lifecycle = "permanent" if new_category in STABLE_CATEGORIES else "review_90d"
        now = utc_now_iso()
        new_due = (
            None
            if lifecycle == "permanent"
            else (datetime.now(timezone.utc) + timedelta(days=self.settings.memory_review_days)).isoformat()
        )
        rag_doc_id = self._sync_memory_to_rag(
            mem_id=memory_id,
            scope_type=mem["scope_type"],
            scope_id=mem["scope_id"],
            category=new_category,
            content=new_content,
            lifecycle_policy=lifecycle,
        )
        self.db.execute(
            """
            UPDATE memories
            SET content = ?, category = ?, lifecycle_policy = ?, status = 'active',
                expired_at = NULL, review_due_at = ?, updated_at = ?, last_refreshed_at = ?,
                rag_document_id = COALESCE(?, rag_document_id)
            WHERE id = ?
            """,
            (new_content, new_category, lifecycle, new_due, now, now, rag_doc_id, memory_id),
        )
        self._audit(memory_id, "updated", actor=actor, details={"category": new_category, "lifecycle_policy": lifecycle})
        return self.get_memory(memory_id) or {}

    def delete_memory(self, memory_id: str, actor: str = "developer") -> dict[str, Any]:
        mem = self.get_memory(memory_id)
        if not mem:
            raise ValueError(f"Memory '{memory_id}' not found")
        self._deactivate_memory(memory_id, "deleted", utc_now_iso())
        self._audit(memory_id, "deleted", actor=actor, details={})
        return self.get_memory(memory_id) or {}

    # ---------- Queries & Audit ----------
    def get_memory(self, memory_id: str) -> dict[str, Any] | None:
        row = self.db.fetchone("SELECT * FROM memories WHERE id = ?", (memory_id,))
        if not row:
            return None
        return {
            "id": row["id"],
            "scope_type": row["scope_type"],
            "scope_id": row["scope_id"],
            "category": row["category"],
            "content": row["content"],
            "lifecycle_policy": row["lifecycle_policy"],
            "status": row["status"],
            "quality_score": float(row["quality_score"]),
            "review_due_at": row["review_due_at"],
            "expired_at": row["expired_at"],
            "superseded_by": row["superseded_by"],
            "rag_document_id": row["rag_document_id"],
            "metadata": from_json(row["metadata_json"], {}),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "last_refreshed_at": row["last_refreshed_at"],
        }

    def list_memories(
        self,
        scope_type: str | None = None,
        scope_id: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses, params = [], []
        if scope_type:
            clauses.append("scope_type = ?")
            params.append(scope_type)
        if scope_id:
            clauses.append("scope_id = ?")
            params.append(scope_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.db.fetchall(
            f"SELECT * FROM memories {where} ORDER BY updated_at DESC",
            tuple(params),
        )
        return [self.get_memory(r["id"]) or {} for r in rows]

    def retrieve_active_memories(
        self,
        scope_type: str,
        scope_id: str,
        query: str = "",
        top_k: int = 5,
    ) -> list[dict[str, Any]]:
        """Retrieve strictly active memories within the authorized (scope_type, scope_id) boundary."""
        # Auto-expire stale review_90d memories before retrieval
        self.run_expiry_sweep()
        active = self.list_memories(scope_type=scope_type, scope_id=scope_id, status="active")
        if not query.strip():
            return active[:top_k]
        q_toks = _tokenize(query)
        scored = []
        for m in active:
            overlap = _jaccard(q_toks, _tokenize(m["content"]))
            bonus = 0.1 if m["lifecycle_policy"] == "permanent" else 0.0
            scored.append((overlap + bonus, m))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [m for _, m in scored[:top_k]]

    def list_audit_logs(self, memory_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        if memory_id:
            rows = self.db.fetchall(
                "SELECT * FROM memory_audit_logs WHERE memory_id = ? ORDER BY created_at DESC LIMIT ?",
                (memory_id, limit),
            )
        else:
            rows = self.db.fetchall(
                "SELECT * FROM memory_audit_logs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            )
        return [
            {
                "id": r["id"],
                "memory_id": r["memory_id"],
                "action": r["action"],
                "actor": r["actor"],
                "details": from_json(r["details_json"], {}),
                "created_at": r["created_at"],
            }
            for r in rows
        ]
