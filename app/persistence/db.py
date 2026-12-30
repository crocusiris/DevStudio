from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.config import get_settings


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str = "") -> str:
    raw = uuid.uuid4().hex[:12]
    return f"{prefix}_{raw}" if prefix else raw


def to_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)


def from_json(raw: str | None, default: Any = None) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    root_path TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    default_branch TEXT NOT NULL DEFAULT 'main',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS harness_tasks (
    id TEXT PRIMARY KEY,
    project_id TEXT,
    workflow_type TEXT NOT NULL,
    title TEXT NOT NULL,
    actor TEXT NOT NULL DEFAULT 'developer',
    status TEXT NOT NULL DEFAULT 'pending',
    input_json TEXT NOT NULL DEFAULT '{}',
    context_json TEXT NOT NULL DEFAULT '{}',
    state_json TEXT NOT NULL DEFAULT '{}',
    checkpoint_json TEXT NOT NULL DEFAULT '{}',
    pending_node TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_harness_tasks_created ON harness_tasks(created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_harness_tasks_status_created ON harness_tasks(status, created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_harness_tasks_workspace_created
    ON harness_tasks(COALESCE(project_id, ''), created_at DESC, id DESC);
DROP INDEX IF EXISTS idx_harness_tasks_status;
DROP INDEX IF EXISTS idx_harness_tasks_project;

CREATE TABLE IF NOT EXISTS harness_events (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    node_name TEXT NOT NULL DEFAULT '',
    actor TEXT NOT NULL DEFAULT 'system',
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY(task_id) REFERENCES harness_tasks(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS harness_artifacts (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    project_id TEXT,
    artifact_type TEXT NOT NULL,
    title TEXT NOT NULL,
    content_format TEXT NOT NULL DEFAULT 'markdown',
    content TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY(task_id) REFERENCES harness_tasks(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_harness_artifacts_task ON harness_artifacts(task_id);

CREATE TABLE IF NOT EXISTS harness_approvals (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    node_name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    reason TEXT NOT NULL DEFAULT '',
    requested_payload_json TEXT NOT NULL DEFAULT '{}',
    reviewer TEXT,
    comment TEXT,
    created_at TEXT NOT NULL,
    decided_at TEXT,
    FOREIGN KEY(task_id) REFERENCES harness_tasks(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_harness_approvals_task ON harness_approvals(task_id);
CREATE INDEX IF NOT EXISTS idx_harness_approvals_pending
    ON harness_approvals(created_at DESC, id DESC, task_id) WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS rag_documents (
    id TEXT PRIMARY KEY,
    collection TEXT NOT NULL,
    source_path TEXT NOT NULL,
    doc_type TEXT NOT NULL DEFAULT 'text',
    version INTEGER NOT NULL DEFAULT 1,
    is_current INTEGER NOT NULL DEFAULT 1,
    content_hash TEXT NOT NULL,
    content TEXT NOT NULL,
    allowed_principals_json TEXT NOT NULL DEFAULT '["*"]',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    valid_from TEXT NOT NULL,
    valid_to TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rag_docs_col_src ON rag_documents(collection, source_path, is_current);

CREATE TABLE IF NOT EXISTS rag_mirror_pending (
    document_id TEXT PRIMARY KEY REFERENCES rag_documents(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS rag_chunks (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL,
    collection TEXT NOT NULL,
    source_path TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    parent_chunk_id TEXT,
    content TEXT NOT NULL,
    parent_context TEXT NOT NULL DEFAULT '',
    token_count INTEGER NOT NULL DEFAULT 0,
    embedding_json TEXT NOT NULL DEFAULT '[]',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    is_current INTEGER NOT NULL DEFAULT 1,
    allowed_principals_json TEXT NOT NULL DEFAULT '["*"]',
    created_at TEXT NOT NULL,
    FOREIGN KEY(document_id) REFERENCES rag_documents(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_rag_chunks_col_cur ON rag_chunks(collection, is_current);
CREATE INDEX IF NOT EXISTS idx_rag_chunks_doc ON rag_chunks(document_id);

CREATE TABLE IF NOT EXISTS rag_gold_sets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    collection TEXT NOT NULL DEFAULT 'default',
    query TEXT NOT NULL,
    expected_chunk_ids_json TEXT NOT NULL DEFAULT '[]',
    expected_sources_json TEXT NOT NULL DEFAULT '[]',
    expected_keywords_json TEXT NOT NULL DEFAULT '[]',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS memory_candidates (
    id TEXT PRIMARY KEY,
    scope_type TEXT NOT NULL DEFAULT 'project',
    scope_id TEXT NOT NULL DEFAULT 'default',
    category TEXT NOT NULL DEFAULT 'preference',
    content TEXT NOT NULL,
    source_task_id TEXT,
    extractor TEXT NOT NULL DEFAULT 'rule',
    quality_score REAL NOT NULL DEFAULT 0.7,
    conflict_memory_id TEXT,
    conflict_summary TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    reviewed_at TEXT,
    reviewed_by TEXT
);
CREATE INDEX IF NOT EXISTS idx_mem_cand_status ON memory_candidates(status);

CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY,
    scope_type TEXT NOT NULL DEFAULT 'project',
    scope_id TEXT NOT NULL DEFAULT 'default',
    category TEXT NOT NULL DEFAULT 'preference',
    content TEXT NOT NULL,
    lifecycle_policy TEXT NOT NULL DEFAULT 'review_90d',
    status TEXT NOT NULL DEFAULT 'active',
    quality_score REAL NOT NULL DEFAULT 0.8,
    review_due_at TEXT,
    expired_at TEXT,
    superseded_by TEXT,
    rag_document_id TEXT,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_refreshed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_memories_scope_status ON memories(scope_type, scope_id, status);

CREATE TABLE IF NOT EXISTS memory_audit_logs (
    id TEXT PRIMARY KEY,
    memory_id TEXT NOT NULL,
    action TEXT NOT NULL,
    actor TEXT NOT NULL DEFAULT 'system',
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS llm_prompts (
    id TEXT PRIMARY KEY,
    prompt_code TEXT NOT NULL,
    version INTEGER NOT NULL,
    agent_code TEXT NOT NULL,
    system_prompt TEXT NOT NULL,
    user_template TEXT NOT NULL DEFAULT '{{input}}',
    is_active INTEGER NOT NULL DEFAULT 1,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(prompt_code, version)
);

CREATE TABLE IF NOT EXISTS llm_agent_configs (
    agent_code TEXT PRIMARY KEY,
    primary_model TEXT NOT NULL,
    fallback_models_json TEXT NOT NULL DEFAULT '[]',
    temperature REAL NOT NULL DEFAULT 0.2,
    max_tokens INTEGER NOT NULL DEFAULT 2048,
    ab_enabled INTEGER NOT NULL DEFAULT 0,
    ab_variant_model TEXT NOT NULL DEFAULT '',
    ab_traffic_ratio REAL NOT NULL DEFAULT 0.0,
    prompt_code TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS llm_traces (
    id TEXT PRIMARY KEY,
    task_id TEXT,
    agent_code TEXT NOT NULL,
    prompt_code TEXT NOT NULL DEFAULT '',
    prompt_version INTEGER NOT NULL DEFAULT 1,
    model TEXT NOT NULL,
    requested_model TEXT NOT NULL,
    fallback_used INTEGER NOT NULL DEFAULT 0,
    ab_variant TEXT NOT NULL DEFAULT 'A',
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0.0,
    latency_ms REAL NOT NULL DEFAULT 0.0,
    status TEXT NOT NULL DEFAULT 'success',
    error TEXT,
    request_preview TEXT NOT NULL DEFAULT '',
    response_preview TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_llm_traces_agent ON llm_traces(agent_code, created_at);

CREATE TABLE IF NOT EXISTS skills (
    skill_code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    version TEXT NOT NULL DEFAULT '1.0.0',
    execution_type TEXT NOT NULL DEFAULT 'prompt',
    permissions_json TEXT NOT NULL DEFAULT '["safe"]',
    risk_level TEXT NOT NULL DEFAULT 'low',
    input_schema_json TEXT NOT NULL DEFAULT '{}',
    output_schema_json TEXT NOT NULL DEFAULT '{}',
    dependencies_json TEXT NOT NULL DEFAULT '{}',
    entrypoint TEXT NOT NULL DEFAULT '',
    prompt_instructions TEXT NOT NULL DEFAULT '',
    package_path TEXT NOT NULL DEFAULT '',
    source_package_id TEXT,
    test_cases_json TEXT NOT NULL DEFAULT '[]',
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS skill_versions (
    id TEXT PRIMARY KEY,
    skill_code TEXT NOT NULL,
    version TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    changelog TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_skill_versions_code ON skill_versions(skill_code, created_at);

CREATE TABLE IF NOT EXISTS skill_approvals (
    approval_key TEXT PRIMARY KEY,
    skill_code TEXT NOT NULL,
    agent_code TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    approved_by TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    permissions_snapshot_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_skill_approvals_pair ON skill_approvals(skill_code, agent_code);

CREATE TABLE IF NOT EXISTS skill_executions (
    id TEXT PRIMARY KEY,
    skill_code TEXT NOT NULL,
    agent_code TEXT NOT NULL,
    task_id TEXT,
    sandbox_mode TEXT NOT NULL DEFAULT 'local',
    status TEXT NOT NULL,
    input_json TEXT NOT NULL DEFAULT '{}',
    output_json TEXT NOT NULL DEFAULT '{}',
    stdout TEXT NOT NULL DEFAULT '',
    stderr TEXT NOT NULL DEFAULT '',
    duration_ms REAL NOT NULL DEFAULT 0.0,
    error TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS skill_test_runs (
    id TEXT PRIMARY KEY,
    skill_code TEXT NOT NULL,
    total_cases INTEGER NOT NULL DEFAULT 0,
    passed_cases INTEGER NOT NULL DEFAULT 0,
    failed_cases INTEGER NOT NULL DEFAULT 0,
    results_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS marketplace_packages (
    id TEXT PRIMARY KEY,
    package_code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    pack_type TEXT NOT NULL,
    version TEXT NOT NULL DEFAULT '1.0.0',
    source_type TEXT NOT NULL DEFAULT 'builtin',
    source_url TEXT NOT NULL DEFAULT '',
    author TEXT NOT NULL DEFAULT 'DevStudio',
    manifest_sha256 TEXT NOT NULL DEFAULT '',
    signature_verified INTEGER NOT NULL DEFAULT 1,
    local_verified INTEGER NOT NULL DEFAULT 1,
    install_count INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'installed',
    manifest_json TEXT NOT NULL DEFAULT '{}',
    installed_resources_json TEXT NOT NULL DEFAULT '[]',
    installed_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workflows (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1,
    definition_json TEXT NOT NULL,
    validation_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workflow_runs (
    id TEXT PRIMARY KEY,
    workflow_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    input_json TEXT NOT NULL DEFAULT '{}',
    definition_json TEXT,
    workflow_version INTEGER,
    output_json TEXT NOT NULL DEFAULT '{}',
    node_states_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS mcp_servers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    transport TEXT NOT NULL DEFAULT 'stdio',
    command TEXT NOT NULL DEFAULT '',
    args_json TEXT NOT NULL DEFAULT '[]',
    url TEXT NOT NULL DEFAULT '',
    env_json TEXT NOT NULL DEFAULT '{}',
    enabled INTEGER NOT NULL DEFAULT 1,
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mcp_tools (
    id TEXT PRIMARY KEY,
    server_id TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    input_schema_json TEXT NOT NULL DEFAULT '{}',
    enabled INTEGER NOT NULL DEFAULT 1,
    approval_status TEXT NOT NULL DEFAULT 'pending',
    approved_by TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    UNIQUE(server_id, tool_name),
    FOREIGN KEY(server_id) REFERENCES mcp_servers(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS mcp_logs (
    id TEXT PRIMARY KEY,
    server_id TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    agent_code TEXT NOT NULL DEFAULT 'mcp_console',
    status TEXT NOT NULL,
    args_json TEXT NOT NULL DEFAULT '{}',
    result_json TEXT NOT NULL DEFAULT '{}',
    error TEXT,
    latency_ms REAL NOT NULL DEFAULT 0.0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS benchmark_runs (
    id TEXT PRIMARY KEY,
    suite TEXT NOT NULL,
    collection TEXT NOT NULL DEFAULT 'default',
    status TEXT NOT NULL DEFAULT 'completed',
    summary_json TEXT NOT NULL DEFAULT '{}',
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
"""


class Database:
    """Thread-safe SQLite database wrapper for DevStudio persistence."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        settings = get_settings()
        self.db_path = Path(db_path) if db_path is not None else settings.resolved_db_path
        if str(self.db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript(SCHEMA_SQL)
                conn.execute("BEGIN IMMEDIATE")
                self._ensure_event_sequences(conn)
                self._ensure_document_versions(conn)
                columns = {r["name"] for r in conn.execute("PRAGMA table_info(workflow_runs)")}
                if "definition_json" not in columns:
                    conn.execute("ALTER TABLE workflow_runs ADD COLUMN definition_json TEXT")
                    conn.execute("ALTER TABLE workflow_runs ADD COLUMN workflow_version INTEGER")
                    # Only a never-edited legacy workflow has an unambiguous definition.
                    conn.execute("""
                        UPDATE workflow_runs SET workflow_version = 1, definition_json = (
                            SELECT definition_json FROM workflows WHERE id = workflow_runs.workflow_id
                        ) WHERE workflow_id IN (SELECT id FROM workflows WHERE version = 1)
                          AND status IN ('running', 'waiting_approval')
                    """)
                conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_task ON workflow_runs(task_id)")
                conn.commit()
            finally:
                conn.close()

    @staticmethod
    def _ensure_document_versions(conn: sqlite3.Connection) -> None:
        index = ("CREATE UNIQUE INDEX IF NOT EXISTS uq_rag_document_version "
                 "ON rag_documents(collection, source_path, version)")
        try:
            conn.execute(index)
        except sqlite3.IntegrityError:
            # Retain every historical document, giving concurrent ties a stable order.
            conn.execute("""
                WITH duplicates AS (
                    SELECT collection, source_path FROM rag_documents
                    GROUP BY collection, source_path, version HAVING COUNT(*) > 1
                ), numbered AS (
                    SELECT id, ROW_NUMBER() OVER (
                        PARTITION BY collection, source_path ORDER BY is_current, version, rowid
                    ) AS sequence FROM rag_documents WHERE (collection, source_path) IN (SELECT * FROM duplicates)
                )
                UPDATE rag_documents SET version = (SELECT sequence FROM numbered WHERE id = rag_documents.id)
                WHERE id IN (SELECT id FROM numbered)
            """)
            conn.execute(index)

    @staticmethod
    def _ensure_event_sequences(conn: sqlite3.Connection) -> None:
        index = "CREATE UNIQUE INDEX IF NOT EXISTS uq_harness_event_seq ON harness_events(task_id, seq)"
        try:
            conn.execute(index)
        except sqlite3.IntegrityError:
            # Earlier concurrent writers could reuse a sequence. Preserve every
            # event, using insertion order to break ties only on affected tasks.
            conn.execute(
                """
                WITH numbered AS (
                    SELECT id, ROW_NUMBER() OVER (PARTITION BY task_id ORDER BY seq, rowid) AS new_seq
                    FROM harness_events
                    WHERE task_id IN (
                        SELECT task_id FROM harness_events GROUP BY task_id, seq HAVING COUNT(*) > 1
                    )
                )
                UPDATE harness_events SET seq = (SELECT new_seq FROM numbered WHERE id = harness_events.id)
                WHERE id IN (SELECT id FROM numbered)
                """
            )
            conn.execute(index)
        conn.execute("DROP INDEX IF EXISTS idx_harness_events_task_seq")

    @contextmanager
    def transaction(self, *, immediate: bool = False) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = self._connect()
            try:
                if immediate:
                    conn.execute("BEGIN IMMEDIATE")
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> int:
        with self.transaction() as conn:
            cur = conn.execute(sql, params)
            return cur.rowcount

    def executemany(self, sql: str, seq_of_params: list[tuple[Any, ...]]) -> int:
        with self.transaction() as conn:
            cur = conn.executemany(sql, seq_of_params)
            return cur.rowcount

    def fetchone(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(sql, params).fetchone()
                return dict(row) if row is not None else None
            finally:
                conn.close()

    def fetchall(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(sql, params).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()


_db_singleton: Database | None = None
_db_lock = threading.Lock()


def get_db() -> Database:
    global _db_singleton
    with _db_lock:
        if _db_singleton is None:
            _db_singleton = Database()
        return _db_singleton


def init_db(db_path: str | Path | None = None) -> Database:
    global _db_singleton
    with _db_lock:
        _db_singleton = Database(db_path=db_path)
        return _db_singleton


def reset_db_singleton() -> None:
    global _db_singleton
    with _db_lock:
        _db_singleton = None
