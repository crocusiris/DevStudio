from __future__ import annotations

from pathlib import Path
from typing import Any

from app.agents.collaboration import model_info
from app.agents.memory_agent import MemoryService
from app.agents.project_analyzer import ProjectAnalyzer
from app.providers.llm import LLMProvider


class LearningCoach:
    """Generates onboarding architecture tours, module handbooks, learning plans, and interactive coaching."""

    def __init__(
        self,
        llm_provider: LLMProvider | None = None,
        analyzer: ProjectAnalyzer | None = None,
        rag_service: Any | None = None,
        memory_service: MemoryService | None = None,
    ) -> None:
        self.llm = llm_provider or LLMProvider()
        self.analyzer = analyzer or ProjectAnalyzer(self.llm)
        self.rag = rag_service
        self.memory = memory_service

    def build_onboarding_kit(
        self,
        repo_path: str | Path,
        learning_goal: str = "Understand system architecture and core workflows",
        experience_level: str = "mid",
        analysis: dict[str, Any] | None = None,
        task_id: str | None = None,
        context: str = "",
    ) -> dict[str, Any]:
        proj = analysis or self.analyzer.analyze(repo_path, task_id=task_id)
        modules = proj.get("modules", [])
        stack = proj.get("summary", {}).get("tech_stack", [])

        # Build module handbook entries
        handbook = []
        for m in modules[:12]:
            role = self._infer_module_role(m["module"])
            handbook.append(
                {
                    "module": m["module"],
                    "role": role,
                    "files": m["files"],
                    "loc": m["loc"],
                    "entry_files": m["sample_files"][:3],
                    "coupling": f"fan-in {m['fan_in']} / fan-out {m['fan_out']}",
                }
            )

        # Build phased learning plan tailored to experience level
        days_scale = {"junior": "Day 1-3 / Day 4-7 / Week 2", "mid": "Day 1 / Day 2-3 / Day 4-5", "senior": "Half-day 1 / Day 1-2 / Day 3"}
        schedule = days_scale.get(experience_level, "Day 1 / Day 2-3 / Day 4-5").split(" / ")
        learning_plan = [
            {
                "phase": f"Phase 1 ({schedule[0]}): 全局架构与入口链路",
                "objectives": [
                    f"了解核心技术栈：{', '.join(stack) or '待识别'}",
                    "梳理入口模块与核心配置加载方式",
                    "本地启动服务并跑通最小测试集",
                ],
                "recommended_reading": [h["module"] for h in handbook[:3]],
            },
            {
                "phase": f"Phase 2 ({schedule[1]}): 核心领域模块深挖",
                "objectives": [
                    f"围绕学习目标深入阅读：{learning_goal}",
                    "跟踪一次完整请求从 API -> 编排图 -> 持久化的状态流转",
                    "识别高耦合模块与治理边界",
                ],
                "recommended_reading": [h["module"] for h in handbook[3:7]] or [h["module"] for h in handbook[:2]],
            },
            {
                "phase": f"Phase 3 ({schedule[2]}): 实战演练与陪练检验",
                "objectives": [
                    "完成一次小范围功能扩展或单元测试补全",
                    "使用 PR 变更风险审查验证改动影响范围",
                    "通过项目陪练问答验证对核心边界的理解",
                ],
                "recommended_reading": [h["module"] for h in handbook[7:10]] or ["tests"],
            },
        ]

        follow_up_questions = [
            f"在 {proj['repo_name']} 中，核心模块之间的数据流和控制流是如何解耦的？",
            f"针对你的目标「{learning_goal}」，哪些高 fan-in 模块修改时最容易引发回归？",
            "如果需要在当前系统中新增一个受治理的外部工具或工作流节点，需要经过哪几层校验？",
        ]

        prompt = (
            f"Repo: {proj['repo_name']}, Stack: {stack}\n"
            f"Learning Goal: {learning_goal} (level={experience_level})\n"
            f"Modules: {[h['module'] + ': ' + h['role'] for h in handbook[:8]]}"
        )
        first = "、".join(m["module"] for m in handbook[:3])
        local = f"围绕「{learning_goal[:100]}」安排了 {len(learning_plan)} 个阶段。"
        local += f"建议先阅读 {first}，再跟踪一次完整调用。" if first else "未扫描到模块，请检查项目路径。"
        llm_res = self.llm.complete("coach", prompt + context, task_id=task_id, local_response=local)

        return {
            "repo_name": proj["repo_name"],
            "learning_goal": learning_goal,
            "experience_level": experience_level,
            "architecture_tour": llm_res["content"],
            "module_handbook": handbook,
            "learning_plan": learning_plan,
            "follow_up_questions": follow_up_questions,
            **model_info(llm_res),
        }

    def ask(
        self,
        question: str,
        repo_path: str | Path = ".",
        collection: str = "default",
        actor: str = "developer",
        scope_id: str = "default",
        scope_type: str = "project",
        history: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        citations: list[dict[str, Any]] = []
        rag_snippets: list[str] = []
        if self.rag is not None:
            try:
                rag_res = self.rag.search(collection=collection, query=question, top_k=4, actor=actor)
                for item in rag_res.get("results", []):
                    citations.append(
                        {
                            "source_path": item["source_path"],
                            "score": item["score"],
                            "snippet": item["content"][:220],
                        }
                    )
                    rag_snippets.append(f"[{item['source_path']}] {item['content'][:320]}")
            except Exception:
                pass

        memories: list[str] = []
        if self.memory is not None:
            try:
                mems = self.memory.retrieve_active_memories(scope_type, scope_id, query=question, top_k=3)
                memories = [f"[{m['category']}] {m['content']}" for m in mems]
            except Exception:
                pass

        hist_text = "\n".join(f"{h.get('role', 'user')}: {h.get('content', '')}" for h in (history or [])[-4:])
        prompt = (
            f"Repository: {repo_path}\n"
            f"Memory scope: {scope_type}/{scope_id}\n"
            f"Developer Question: {question}\n"
            f"History:\n{hist_text or '(none)'}\n"
            f"RAG Evidence:\n{chr(10).join(rag_snippets) or '(no indexed docs yet)'}\n"
            f"Team Memories:\n{chr(10).join(memories) or '(no active memories)'}"
        )
        llm_res = self.llm.complete("coach", prompt)

        return {
            "question": question,
            "answer": llm_res["content"],
            "citations": citations,
            "active_memories_used": memories,
            "follow_up_questions": [
                "你想进一步查看这个模块的调用链或测试覆盖情况吗？",
                "是否需要把刚才确认的架构约定沉淀为项目长期记忆？",
            ],
            "llm_trace_id": llm_res["trace_id"],
        }

    def _infer_module_role(self, module_name: str) -> str:
        mapping = {
            "app/api": "FastAPI REST 与 SSE 接口路由层",
            "app/agents": "多 Agent 核心业务能力（项目分析、代码审查、记忆、学习陪练）",
            "app/graphs": "LangGraph 多 Agent 编排图与可视化 Workflow 编译器",
            "app/harness": "Harness 运行时治理（上下文、事件时间线、策略、产物、审批恢复）",
            "app/providers": "外部与本地能力抽象（LLM 可观测路由、RAG 混合检索、MCP 协议）",
            "app/skills": "Skill 插件注册、契约校验、严格审批、版本回滚与 Docker 沙箱",
            "app/marketplace": "插件市场预览、安装、可信校验与 SKILL.md 兼容层",
            "app/persistence": "SQLite 默认存储与可选 PostgreSQL/pgvector 持久化层",
            "app/benchmarks": "多维 Benchmark 评测与 RAG Gold Set 指标计算",
            "app/schemas": "全局 Pydantic 数据契约模型",
            "web": "React 响应式多 Agent 工作台与可视化 Workflow 画布",
            "scripts": "本地 MCP Server 与自动化验证脚本",
            "docs": "架构设计、治理规范与实现说明文档",
            "tests": "单元测试、契约测试与集成测试套件",
        }
        for prefix, desc in mapping.items():
            if module_name == prefix or module_name.startswith(prefix + "/"):
                return desc
        return "项目业务与支撑模块"
