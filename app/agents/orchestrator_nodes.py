from __future__ import annotations

from typing import Any

from app.harness.policy import PolicyEngine
from app.providers.llm import LLMProvider


class PlannerAgent:
    """Produces workflow-specific execution plans for multi-agent graphs."""

    def __init__(self, llm_provider: LLMProvider | None = None) -> None:
        self.llm = llm_provider or LLMProvider()

    def plan(self, workflow_type: str, title: str, input_payload: dict[str, Any], task_id: str | None = None) -> dict[str, Any]:
        templates = {
            "pr_review": [
                "Scan repository baseline & module dependencies",
                "Parse PR diff, trace call-chain impact, run rule & semantic checks",
                "Retrieve governed RAG norms & active team memories",
                "Run supervisor risk & policy gate check (human approval if required)",
                "Compile auditable PR Risk Review Report artifact",
            ],
            "onboarding": [
                "Scan repository structure, tech stack, and module responsibilities",
                "Query governed RAG knowledge base & active team architectural rules",
                "Build architecture tour, module handbook, and phased learning plan",
                "Supervisor completeness check",
                "Publish Onboarding Guide & Coach Starter artifact",
            ],
            "architecture_governance": [
                "Analyze repository modules, coupling graph, cycles, hotspots & standards",
                "Retrieve historical architectural decisions & active team standards from RAG/Memory",
                "Prioritize tech debt & architecture drift governance actions",
                "Supervisor policy gate check",
                "Generate Architecture & Tech Debt Governance Report artifact",
            ],
        }
        steps = templates.get(workflow_type, ["Analyze context", "Execute agents", "Report results"])
        llm_res = self.llm.complete(
            "planner",
            f"Workflow: {workflow_type}\nTitle: {title}\nPlanned Steps: {steps}\nInput Keys: {list(input_payload.keys())}",
            task_id=task_id,
        )
        return {
            "workflow_type": workflow_type,
            "steps": steps,
            "rationale": llm_res["content"],
            "llm_trace_id": llm_res["trace_id"],
        }


class SupervisorAgent:
    """Evaluates evidence quality, aggregates findings, and triggers policy/approval gates."""

    def __init__(self, llm_provider: LLMProvider | None = None, policy_engine: PolicyEngine | None = None) -> None:
        self.llm = llm_provider or LLMProvider()
        self.policy = policy_engine or PolicyEngine()

    def supervise(
        self,
        workflow_type: str,
        require_approval: bool,
        analysis: dict[str, Any] | None = None,
        review: dict[str, Any] | None = None,
        rag_result: dict[str, Any] | None = None,
        task_id: str | None = None,
    ) -> dict[str, Any]:
        findings: list[dict[str, Any]] = []
        if analysis:
            findings.extend(analysis.get("findings", []))
        if review:
            findings.extend(review.get("findings", []))

        risk_score = max(
            float((analysis or {}).get("summary", {}).get("risk_score", 0.0)),
            float((review or {}).get("risk_score", 0.0)),
        )
        decision = self.policy.evaluate_gate(
            workflow_type=workflow_type,
            require_approval_flag=require_approval,
            findings=findings,
            risk_score=risk_score,
        )
        llm_res = self.llm.complete(
            "supervisor",
            f"Workflow: {workflow_type}\nFindings count: {len(findings)}\nRisk score: {risk_score}\nPolicy: {decision.to_dict()}",
            task_id=task_id,
        )
        return {
            "total_findings": len(findings),
            "risk_score": risk_score,
            "policy_decision": decision.to_dict(),
            "requires_approval": decision.requires_approval,
            "rag_hits_count": len((rag_result or {}).get("hits", [])),
            "notes": llm_res["content"],
            "llm_trace_id": llm_res["trace_id"],
        }


class ReporterAgent:
    """Generates clean, auditable Markdown governance reports from multi-agent state."""

    def __init__(self, llm_provider: LLMProvider | None = None) -> None:
        self.llm = llm_provider or LLMProvider()

    def build_report(self, state: dict[str, Any], task_id: str | None = None) -> dict[str, Any]:
        wf = state.get("workflow_type", "pr_review")
        title = state.get("title", "DevStudio Governance Report")
        analysis = state.get("analysis") or {}
        review = state.get("review") or {}
        onboarding = state.get("onboarding") or {}
        rag_res = state.get("rag_result") or {}
        sup = state.get("supervision") or {}

        lines = [f"# {title}", "", f"- **工作流类型**: `{wf}`"]
        if state.get("approval_status"):
            lines.append(
                f"- **人工审核状态**: `{state.get('approval_status')}` "
                f"(审核人: `{state.get('approval_reviewer', 'N/A')}`)"
            )
        lines.append(f"- **综合风险评分**: `{sup.get('risk_score', 0.0)}`")
        lines.append("")

        if wf == "pr_review" and review:
            verdict = review.get("verdict") or "UNAVAILABLE"
            lines.extend(
                [
                    "## 1. PR 变更风险审查结论",
                    f"- **审核判定 (Verdict)**: `{verdict}`",
                    f"- **变更文件数**: {len(review.get('changed_files', []))} (+{review.get('added_line_count', 0)} / -{review.get('removed_line_count', 0)})",
                    f"- **变更符号**: {', '.join(review.get('changed_symbols', [])[:10]) or '无'}",
                    f"- **下游调用链波及文件**: {len(review.get('impacted_callers', []))}",
                    "",
                ]
            )
            if review.get("diff_error"):
                lines.append(f"- **差异读取失败**: {review.get('diff_error')}")
                lines.append("")
            if verdict in {"NO_CHANGES", "UNAVAILABLE"}:
                lines.append("本次没有可审查的有效变更，因此不给出通过结论。")
                lines.append("")
            else:
                lines.append("### 风险发现")
                for f in review.get("findings", []) or []:
                    lines.append(f"- **[{f.get('severity', 'info').upper()}] {f.get('title')}** (`{f.get('file', '*')}`) — {f.get('recommendation')}")
                if not review.get("findings"):
                    lines.append("- 未发现高风险静态规则违规。")
                lines.append("")
                lines.append("### 测试缺口")
                for gap in review.get("test_gaps", []) or []:
                    lines.append(f"- `{gap['file']}`: {gap['reason']}")
                if not review.get("test_gaps"):
                    lines.append("- 变更文件已具备对应测试覆盖或无源码变更。")
                lines.append("")

        elif wf == "onboarding" and onboarding:
            lines.extend(
                [
                    "## 1. 项目入职与架构导览",
                    f"- **仓库**: `{onboarding.get('repo_name', '')}`",
                    f"- **学习目标**: {onboarding.get('learning_goal', '')}",
                    f"- **开发者阶段**: `{onboarding.get('experience_level', 'mid')}`",
                    "",
                    "### 核心模块手册",
                ]
            )
            for m in onboarding.get("module_handbook", [])[:10]:
                lines.append(f"- **`{m['module']}`** ({m['files']} 文件 / {m['loc']} LOC, {m['coupling']}): {m['role']}")
            lines.append("")
            lines.append("### 分阶段学习计划")
            for p in onboarding.get("learning_plan", []):
                lines.append(f"- **{p['phase']}**: {'; '.join(p['objectives'])}")
            lines.append("")
            lines.append("### 陪练自测追问")
            for q in onboarding.get("follow_up_questions", []):
                lines.append(f"- {q}")
            lines.append("")

        elif wf == "architecture_governance" and analysis:
            summary = analysis.get("summary", {})
            lines.extend(
                [
                    "## 1. 架构与技术债治理总览",
                    f"- **仓库**: `{analysis.get('repo_name', '')}` | **文件数**: {summary.get('total_files', 0)} | **总代码行**: {summary.get('total_loc', 0)}",
                    f"- **识别技术栈**: {', '.join(summary.get('tech_stack', [])) or 'N/A'}",
                    f"- **循环依赖数**: {len(analysis.get('dependency_graph', {}).get('cycles', []))}",
                    "",
                    "### 优先级治理清单",
                ]
            )
            for f in analysis.get("findings", []):
                lines.append(
                    f"- **[{f.get('priority', 'P1')} | {f.get('severity', 'medium').upper()}] {f.get('title')}** — {f.get('recommendation')}"
                )
            if not analysis.get("findings"):
                lines.append("- 当前仓库架构边界清晰，未发现显著耦合漂移。")
            lines.append("")
            checks = analysis.get("standard_checks") or []
            if checks:
                lines.append("### 团队规范核对")
                for check in checks:
                    compliant = check.get("compliant")
                    label = "合规" if compliant is True else "不合规" if compliant is False else "未评估"
                    lines.append(f"- **{check.get('standard')}**: {label}。{check.get('notes', '')}")
                lines.append("")

        if rag_res.get("hits") or rag_res.get("memories"):
            lines.append("## 2. 引用的项目知识与长期记忆")
            for h in rag_res.get("hits", [])[:4]:
                lines.append(f"- `[RAG:{h.get('source_path')}]` (score={h.get('score')}): {h.get('content', '')[:120]}")
            for m in rag_res.get("memories", [])[:4]:
                lines.append(f"- `[Memory:{m.get('category')}]` {m.get('content', '')}")
            lines.append("")

        llm_res = self.llm.complete("reporter", "\n".join(lines)[:2000], task_id=task_id)
        lines.extend(["## 3. 执行摘要与后续建议", "", llm_res["content"]])
        markdown = "\n".join(lines)
        return {
            "title": f"{title} - 治理报告",
            "markdown": markdown,
            "llm_trace_id": llm_res["trace_id"],
        }
