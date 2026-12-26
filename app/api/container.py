from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from filelock import FileLock

from app.agents.memory_agent import MemoryService
from app.agents.project_analyzer import ProjectAnalyzer
from app.benchmarks.engine import BenchmarkEngine
from app.config import get_settings
from app.graphs.multi_agent_graph import MultiAgentOrchestrator
from app.graphs.workflow_compiler import WorkflowCompilerService
from app.harness.runtime import HarnessRuntime
from app.marketplace.service import MarketplaceService
from app.persistence.db import Database, from_json, get_db, new_id, to_json, utc_now_iso
from app.providers.llm import LLMProvider
from app.providers.mcp import McpService
from app.providers.rag import RagService
from app.skills.registry import SkillRegistry


class ProjectStore:
    """Repository for registered engineering projects."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self._seed_self_project()

    def _seed_self_project(self) -> None:
        name = "DevStudio (Current Workspace)"
        description = "Self-hosted DevStudio open-source multi-agent engineering governance repository."
        root = str(get_settings().project_root)
        first = self.db.fetchone("SELECT * FROM projects ORDER BY rowid LIMIT 1")
        if not first:
            self.create(name, root, description, default_branch="master", metadata={"managed_workspace": True})
            return
        metadata = from_json(first["metadata_json"], {})
        legacy = (not metadata and first["name"] == name and first["description"] == description
                  and first["default_branch"] == "master")
        if (legacy or metadata.get("managed_workspace")) and first["root_path"] != root:
            self.db.execute(
                "UPDATE projects SET root_path = ?, metadata_json = ?, updated_at = ? WHERE id = ?",
                (root, to_json({**metadata, "managed_workspace": True}), utc_now_iso(), first["id"]),
            )

    def create(
        self,
        name: str,
        root_path: str,
        description: str = "",
        default_branch: str = "main",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        pid = new_id("prj")
        now = utc_now_iso()
        resolved = str(Path(root_path).expanduser().resolve())
        self.db.execute(
            """
            INSERT INTO projects (id, name, root_path, description, default_branch, metadata_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (pid, name, resolved, description, default_branch, to_json(metadata or {}), now, now),
        )
        return self.get(pid) or {}

    def get(self, project_id: str) -> dict[str, Any] | None:
        row = self.db.fetchone("SELECT * FROM projects WHERE id = ?", (project_id,))
        if not row:
            return None
        return {
            "id": row["id"],
            "name": row["name"],
            "root_path": row["root_path"],
            "description": row["description"],
            "default_branch": row["default_branch"],
            "metadata": from_json(row["metadata_json"], {}),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_all(self) -> list[dict[str, Any]]:
        rows = self.db.fetchall("SELECT * FROM projects ORDER BY updated_at DESC")
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "root_path": r["root_path"],
                "description": r["description"],
                "default_branch": r["default_branch"],
                "metadata": from_json(r["metadata_json"], {}),
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def delete(self, project_id: str) -> bool:
        return self.db.execute("DELETE FROM projects WHERE id = ?", (project_id,)) > 0


class ServiceContainer:
    """Unified dependency container wiring all DevStudio subsystems together."""

    def __init__(self, db: Database | None = None) -> None:
        self.settings = get_settings()
        path = db.db_path if db is not None else self.settings.resolved_db_path
        # Several seeders span multiple transactions and start local processes.
        # Serialize bootstrap across Uvicorn workers without holding a SQLite write lock.
        with FileLock(f"{path.resolve()}.startup.lock", timeout=120):
            self.db = db or get_db()
            self._initialize()

    def _initialize(self) -> None:
        self.projects = ProjectStore(self.db)
        self.llm = LLMProvider(self.db)
        self.rag = RagService(db=self.db, llm_provider=self.llm)
        self.mcp = McpService(db=self.db)
        self.harness = HarnessRuntime(db=self.db)
        self.harness.recover_interrupted()
        self.memory = MemoryService(db=self.db, llm_provider=self.llm, rag_service=self.rag)
        self.skills = SkillRegistry(
            db=self.db,
            llm_provider=self.llm,
            rag_service=self.rag,
            mcp_service=self.mcp,
        )
        self.workflows = WorkflowCompilerService(
            db=self.db,
            harness=self.harness,
            llm_provider=self.llm,
            rag_service=self.rag,
            skill_registry=self.skills,
            mcp_service=self.mcp,
        )
        self.marketplace = MarketplaceService(
            db=self.db,
            skill_registry=self.skills,
            rag_service=self.rag,
            mcp_service=self.mcp,
            llm_provider=self.llm,
            workflow_service=self.workflows,
        )
        self.marketplace.seed_builtin_packs()
        self.orchestrator = MultiAgentOrchestrator(
            harness=self.harness,
            llm_provider=self.llm,
            rag_service=self.rag,
            memory_service=self.memory,
        )
        self.analyzer = ProjectAnalyzer(self.llm)
        self.benchmarks = BenchmarkEngine(
            db=self.db,
            rag_service=self.rag,
            llm_provider=self.llm,
            workflow_service=self.workflows,
            mcp_service=self.mcp,
            orchestrator=self.orchestrator,
        )

    def resolve_repo_path(self, project_id: str | None = None, repo_path: str | None = None) -> str:
        if repo_path is not None and not repo_path.strip():
            raise ValueError("Repository path must not be empty")
        path = Path(repo_path).expanduser().resolve() if repo_path else None
        if project_id is not None:
            proj = self.projects.get(project_id)
            if not proj:
                raise ValueError(f"Project '{project_id}' not found")
            if path is not None and path != Path(proj["root_path"]).resolve():
                raise ValueError("Repository path does not match the registered project")
            return proj["root_path"]
        return str(path or self.settings.project_root.resolve())

    def system_status(self) -> dict[str, Any]:
        row = self.db.fetchone(
            """
            SELECT
              (SELECT COUNT(*) FROM projects) AS projects,
              (SELECT COUNT(*) FROM harness_tasks) AS tasks,
              (SELECT COUNT(*) FROM harness_approvals WHERE status = 'pending') AS pending_approvals,
              (SELECT COUNT(*) FROM workflows) AS workflows,
              (SELECT COUNT(*) FROM rag_documents WHERE is_current = 1) AS rag_documents,
              (SELECT COUNT(*) FROM memories WHERE status = 'active') AS memories_active,
              (SELECT COUNT(*) FROM skills) AS skills,
              (SELECT COUNT(*) FROM marketplace_packages WHERE status = 'installed') AS marketplace_installed,
              (SELECT COUNT(*) FROM mcp_servers) AS mcp_servers,
              (SELECT COUNT(*) FROM llm_traces) AS llm_traces
            """
        ) or {}
        counts = {key: int(row.get(key) or 0) for key in (
            "projects", "tasks", "pending_approvals", "workflows", "rag_documents",
            "memories_active", "skills", "marketplace_installed", "mcp_servers", "llm_traces",
        )}
        return {
            "status": "ok",
            "version": "0.1.0",
            **self.rag.mirror_status(),
            "rag_reranker": self.settings.rag_reranker,
            "sandbox": self.skills.sandbox.get_sandbox_status(),
            "counts": counts,
        }


_container_lock = threading.Lock()
_container: ServiceContainer | None = None


def get_container() -> ServiceContainer:
    global _container
    with _container_lock:
        if _container is None:
            _container = ServiceContainer()
        return _container


def reset_container(db: Database | None = None) -> ServiceContainer:
    global _container
    with _container_lock:
        _container = ServiceContainer(db=db)
        return _container
