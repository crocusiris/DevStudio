from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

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
        existing = self.db.fetchone("SELECT COUNT(*) AS cnt FROM projects")
        if existing and int(existing["cnt"]) > 0:
            return
        root = str(get_settings().project_root)
        self.create(
            name="DevStudio (Current Workspace)",
            root_path=root,
            description="Self-hosted DevStudio open-source multi-agent engineering governance repository.",
            default_branch="master",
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
        self.db = db or get_db()
        self.projects = ProjectStore(self.db)
        self.llm = LLMProvider(self.db)
        self.rag = RagService(db=self.db, llm_provider=self.llm)
        self.mcp = McpService(db=self.db)
        self.harness = HarnessRuntime(db=self.db)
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
        if repo_path:
            return str(Path(repo_path).expanduser().resolve())
        if project_id:
            proj = self.projects.get(project_id)
            if proj:
                return proj["root_path"]
        projects = self.projects.list_all()
        if projects:
            return projects[0]["root_path"]
        return str(self.settings.project_root)

    def system_status(self) -> dict[str, Any]:
        counts = {
            "projects": int((self.db.fetchone("SELECT COUNT(*) AS c FROM projects") or {"c": 0})["c"]),
            "tasks": int((self.db.fetchone("SELECT COUNT(*) AS c FROM harness_tasks") or {"c": 0})["c"]),
            "pending_approvals": int(
                (self.db.fetchone("SELECT COUNT(*) AS c FROM harness_approvals WHERE status = 'pending'") or {"c": 0})["c"]
            ),
            "workflows": int((self.db.fetchone("SELECT COUNT(*) AS c FROM workflows") or {"c": 0})["c"]),
            "rag_documents": int(
                (self.db.fetchone("SELECT COUNT(*) AS c FROM rag_documents WHERE is_current = 1") or {"c": 0})["c"]
            ),
            "memories_active": int(
                (self.db.fetchone("SELECT COUNT(*) AS c FROM memories WHERE status = 'active'") or {"c": 0})["c"]
            ),
            "skills": int((self.db.fetchone("SELECT COUNT(*) AS c FROM skills") or {"c": 0})["c"]),
            "marketplace_installed": int(
                (self.db.fetchone("SELECT COUNT(*) AS c FROM marketplace_packages WHERE status = 'installed'") or {"c": 0})["c"]
            ),
            "mcp_servers": int((self.db.fetchone("SELECT COUNT(*) AS c FROM mcp_servers") or {"c": 0})["c"]),
            "llm_traces": int((self.db.fetchone("SELECT COUNT(*) AS c FROM llm_traces") or {"c": 0})["c"]),
        }
        return {
            "status": "ok",
            "version": "0.1.0",
            "db_backend": "pgvector+sqlite" if bool(self.settings.pgvector_dsn) else "sqlite",
            "pgvector_enabled": bool(self.settings.pgvector_dsn),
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
