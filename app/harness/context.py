from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class TaskContext:
    """Unified execution context shared across agents, workflows, RAG, memory, and governance gates."""

    task_id: str
    workflow_type: str
    title: str
    actor: str = "developer"
    project_id: str | None = None
    repo_path: str = "."
    collection: str = "default"
    memory_scope_type: str = "project"
    memory_scope_id: str = "default"
    require_approval: bool = False
    principals: list[str] = field(default_factory=lambda: ["*"])
    policies: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "workflow_type": self.workflow_type,
            "title": self.title,
            "actor": self.actor,
            "project_id": self.project_id,
            "repo_path": self.repo_path,
            "collection": self.collection,
            "memory_scope_type": self.memory_scope_type,
            "memory_scope_id": self.memory_scope_id,
            "require_approval": self.require_approval,
            "principals": self.principals,
            "policies": self.policies,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TaskContext":
        return cls(
            task_id=data["task_id"],
            workflow_type=data["workflow_type"],
            title=data.get("title", ""),
            actor=data.get("actor", "developer"),
            project_id=data.get("project_id"),
            repo_path=data.get("repo_path", "."),
            collection=data.get("collection", "default"),
            memory_scope_type=data.get("memory_scope_type", "project"),
            memory_scope_id=data.get("memory_scope_id", "default"),
            require_approval=bool(data.get("require_approval", False)),
            principals=list(data.get("principals") or ["*"]),
            policies=dict(data.get("policies") or {}),
            metadata=dict(data.get("metadata") or {}),
        )
