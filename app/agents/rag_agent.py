from __future__ import annotations

from typing import Any

from app.agents.memory_agent import MemoryService
from app.agents.collaboration import model_info
from app.providers.llm import LLMProvider


class RagAgent:
    """Queries governed project RAG + scoped active memories and produces cited synthesis."""

    def __init__(
        self,
        rag_service: Any | None = None,
        memory_service: MemoryService | None = None,
        llm_provider: LLMProvider | None = None,
    ) -> None:
        self.rag = rag_service
        self.memory = memory_service
        self.llm = llm_provider or LLMProvider()

    def run(
        self,
        query: str,
        collection: str = "default",
        actor: str = "*",
        memory_scope_type: str = "project",
        memory_scope_id: str = "default",
        top_k: int = 5,
        task_id: str | None = None,
        context: str = "",
    ) -> dict[str, Any]:
        rag_hits: list[dict[str, Any]] = []
        backend = "sqlite"
        reranker_used = "none"
        if self.rag is not None:
            res = self.rag.search(collection=collection, query=query, top_k=top_k, actor=actor)
            rag_hits = res.get("results", [])
            backend = res.get("backend", "sqlite")
            reranker_used = res.get("reranker_used", "none")

        memories: list[dict[str, Any]] = []
        if self.memory is not None:
            memories = self.memory.retrieve_active_memories(
                scope_type=memory_scope_type,
                scope_id=memory_scope_id,
                query=query,
                top_k=4,
            )

        evidence_lines = [
            f"- [{h['source_path']}] (score={h['score']}): {h['content'][:260]}" for h in rag_hits
        ]
        mem_lines = [
            f"- [{m['category']}|{m['lifecycle_policy']}] {m['content']}" for m in memories
        ]
        prompt = (
            f"Question: {query}\n"
            f"RAG Evidence ({len(rag_hits)}):\n{chr(10).join(evidence_lines) or '(none)'}\n"
            f"Active Scoped Memories ({len(memories)}):\n{chr(10).join(mem_lines) or '(none)'}"
        )
        local = f"检索到 {len(rag_hits)} 条资料和 {len(memories)} 条已确认记忆。"
        if rag_hits:
            local += f"首条依据来自 {rag_hits[0]['source_path']}，请核对适用范围。"
        elif not memories:
            local += "缺少可引用的团队约定，不能据此判定合规。"
        llm_res = self.llm.complete("rag", prompt + context, task_id=task_id, local_response=local)
        return {
            "query": query,
            "collection": collection,
            "backend": backend,
            "reranker_used": reranker_used,
            "hits": rag_hits,
            "memories": memories,
            "synthesis": llm_res["content"],
            **model_info(llm_res),
        }
