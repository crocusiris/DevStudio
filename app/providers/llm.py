from __future__ import annotations

import hashlib
import json
import random
import re
import time
from typing import Any

import httpx
import tiktoken

from app.config import get_settings
from app.persistence.db import Database, from_json, get_db, new_id, to_json, utc_now_iso


DEFAULT_PROMPTS: list[dict[str, str]] = [
    {
        "prompt_code": "planner_default",
        "agent_code": "planner",
        "system_prompt": (
            "You are DevStudio Planner Agent. Given a software engineering governance task "
            "(PR risk review, onboarding, or architecture governance), produce an explicit "
            "multi-step execution plan with risk checkpoints and required evidence."
        ),
        "user_template": "Task type: {{workflow_type}}\nGoal: {{goal}}\nContext: {{context}}",
        "notes": "Initial planner prompt",
    },
    {
        "prompt_code": "analyzer_default",
        "agent_code": "analyzer",
        "system_prompt": (
            "You are DevStudio Project Analyzer Agent. Inspect repository structure, tech stack, "
            "module boundaries, coupling risks, and architectural drift."
        ),
        "user_template": "Repository summary:\n{{repo_summary}}\nStandards:\n{{standards}}",
        "notes": "Initial project analyzer prompt",
    },
    {
        "prompt_code": "reviewer_default",
        "agent_code": "reviewer",
        "system_prompt": (
            "You are DevStudio Code Reviewer Agent. Perform semantic and call-chain risk analysis "
            "on Pull Request diffs, identify regression risks and missing tests, and give an auditable verdict."
        ),
        "user_template": "Diff:\n{{diff}}\nImpacted symbols:\n{{impact}}",
        "notes": "Initial PR reviewer prompt",
    },
    {
        "prompt_code": "rag_default",
        "agent_code": "rag",
        "system_prompt": (
            "You are DevStudio RAG Knowledge Agent. Answer strictly using cited project knowledge "
            "and confirmed team memories."
        ),
        "user_template": "Question: {{question}}\nRetrieved Evidence:\n{{evidence}}",
        "notes": "Initial RAG synthesis prompt",
    },
    {
        "prompt_code": "supervisor_default",
        "agent_code": "supervisor",
        "system_prompt": (
            "You are DevStudio Governance Supervisor. Validate completeness of evidence, check policy gates, "
            "and decide whether human approval is required before finalizing."
        ),
        "user_template": "Findings summary:\n{{findings}}\nPolicy checks:\n{{policies}}",
        "notes": "Initial supervisor prompt",
    },
    {
        "prompt_code": "reporter_default",
        "agent_code": "reporter",
        "system_prompt": (
            "You are DevStudio Reporter Agent. Synthesize structured, auditable Markdown governance reports "
            "with actionable recommendations and traceable citations."
        ),
        "user_template": "Workflow output:\n{{payload}}",
        "notes": "Initial reporter prompt",
    },
    {
        "prompt_code": "coach_default",
        "agent_code": "coach",
        "system_prompt": (
            "You are DevStudio Onboarding Coach. Guide new engineers through the codebase architecture, "
            "module responsibilities, learning plans, and follow-up quiz questions."
        ),
        "user_template": "Question: {{question}}\nProject context:\n{{context}}",
        "notes": "Initial learning coach prompt",
    },
    {
        "prompt_code": "memory_default",
        "agent_code": "memory",
        "system_prompt": (
            "You are DevStudio Memory Curator. Extract durable team rules, architecture decisions, "
            "and coding preferences as structured JSON candidates."
        ),
        "user_template": "Conversation/Task text:\n{{text}}",
        "notes": "Initial memory extractor prompt",
    },
    {
        "prompt_code": "reranker_default",
        "agent_code": "reranker",
        "system_prompt": (
            "You are a precision retrieval reranker. Given a query and numbered candidate chunks, "
            "return a JSON list of {\"chunk_id\": str, \"score\": float} sorted by relevance (0.0-1.0)."
        ),
        "user_template": "Query: {{query}}\nCandidates:\n{{candidates}}",
        "notes": "Optional LLM RAG reranker prompt",
    },
    {
        "prompt_code": "skill_runner_default",
        "agent_code": "skill_runner",
        "system_prompt": (
            "You are DevStudio Prompt Skill Executor. Follow the skill instructions strictly without executing external code."
        ),
        "user_template": "Skill instructions:\n{{instructions}}\nInputs:\n{{inputs}}",
        "notes": "Prompt skill execution prompt",
    },
]

# Approximate per-1K token USD pricing table for cost observability
MODEL_PRICING_PER_1K: dict[str, tuple[float, float]] = {
    "local-heuristic-v1": (0.0, 0.0),
    "local-heuristic-v2": (0.0, 0.0),
    "gpt-4o-mini": (0.00015, 0.00060),
    "gpt-4o": (0.0025, 0.0100),
    "kimi-k2": (0.0006, 0.0024),
    "moonshot-v1-32k": (0.0012, 0.0024),
    "deepseek-chat": (0.00014, 0.00028),
}


def _estimate_tokens(text: str) -> int:
    if not text:
        return 0
    try:
        enc = tiktoken.get_encoding("cl100k_base")
        return len(enc.encode(text))
    except Exception:
        return max(1, len(text) // 4)


def _estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    in_price, out_price = MODEL_PRICING_PER_1K.get(model, (0.0005, 0.0015))
    return round((input_tokens / 1000.0) * in_price + (output_tokens / 1000.0) * out_price, 6)


class LLMProvider:
    """Governed LLM Provider with prompt versioning, per-agent routing, fallback, A/B testing, and traces."""

    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()
        self.settings = get_settings()
        self._seed_defaults()

    def _seed_defaults(self) -> None:
        now = utc_now_iso()
        for item in DEFAULT_PROMPTS:
            existing = self.db.fetchone(
                "SELECT id FROM llm_prompts WHERE prompt_code = ? AND version = 1",
                (item["prompt_code"],),
            )
            if not existing:
                self.db.execute(
                    """
                    INSERT INTO llm_prompts
                        (id, prompt_code, version, agent_code, system_prompt, user_template, is_active, notes, created_at)
                    VALUES (?, ?, 1, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        new_id("prm"),
                        item["prompt_code"],
                        item["agent_code"],
                        item["system_prompt"],
                        item["user_template"],
                        item["notes"],
                        now,
                    ),
                )
            cfg = self.db.fetchone(
                "SELECT agent_code FROM llm_agent_configs WHERE agent_code = ?",
                (item["agent_code"],),
            )
            if not cfg:
                fallback_models = [self.settings.llm_fallback_model]
                if "local-heuristic-v1" not in fallback_models:
                    fallback_models.append("local-heuristic-v1")
                self.db.execute(
                    """
                    INSERT INTO llm_agent_configs
                        (agent_code, primary_model, fallback_models_json, temperature, max_tokens,
                         ab_enabled, ab_variant_model, ab_traffic_ratio, prompt_code, updated_at)
                    VALUES (?, ?, ?, 0.2, 2048, 0, '', 0.0, ?, ?)
                    """,
                    (
                        item["agent_code"],
                        self.settings.llm_default_model,
                        to_json(fallback_models),
                        item["prompt_code"],
                        now,
                    ),
                )

    # ---------- Prompt Versioning ----------
    def create_prompt_version(
        self,
        prompt_code: str,
        agent_code: str,
        system_prompt: str,
        user_template: str = "{{input}}",
        notes: str = "",
        activate: bool = True,
    ) -> dict[str, Any]:
        row = self.db.fetchone(
            "SELECT MAX(version) AS max_ver FROM llm_prompts WHERE prompt_code = ?",
            (prompt_code,),
        )
        next_version = int((row["max_ver"] or 0) + 1) if row else 1
        now = utc_now_iso()
        pid = new_id("prm")
        with self.db.transaction() as conn:
            if activate:
                conn.execute(
                    "UPDATE llm_prompts SET is_active = 0 WHERE prompt_code = ?",
                    (prompt_code,),
                )
            conn.execute(
                """
                INSERT INTO llm_prompts
                    (id, prompt_code, version, agent_code, system_prompt, user_template, is_active, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid,
                    prompt_code,
                    next_version,
                    agent_code,
                    system_prompt,
                    user_template,
                    1 if activate else 0,
                    notes,
                    now,
                ),
            )
        return self.get_prompt(prompt_code, version=next_version) or {}

    def activate_prompt_version(self, prompt_code: str, version: int) -> dict[str, Any]:
        target = self.get_prompt(prompt_code, version=version)
        if not target:
            raise ValueError(f"Prompt {prompt_code} v{version} not found")
        with self.db.transaction() as conn:
            conn.execute("UPDATE llm_prompts SET is_active = 0 WHERE prompt_code = ?", (prompt_code,))
            conn.execute(
                "UPDATE llm_prompts SET is_active = 1 WHERE prompt_code = ? AND version = ?",
                (prompt_code, version),
            )
        return self.get_prompt(prompt_code, version=version) or {}

    def get_prompt(self, prompt_code: str, version: int | None = None) -> dict[str, Any] | None:
        if version is not None:
            row = self.db.fetchone(
                "SELECT * FROM llm_prompts WHERE prompt_code = ? AND version = ?",
                (prompt_code, version),
            )
        else:
            row = self.db.fetchone(
                "SELECT * FROM llm_prompts WHERE prompt_code = ? AND is_active = 1 ORDER BY version DESC LIMIT 1",
                (prompt_code,),
            )
        if not row:
            return None
        row["is_active"] = bool(row["is_active"])
        return row

    def list_prompts(self, agent_code: str | None = None) -> list[dict[str, Any]]:
        if agent_code:
            rows = self.db.fetchall(
                "SELECT * FROM llm_prompts WHERE agent_code = ? ORDER BY prompt_code, version DESC",
                (agent_code,),
            )
        else:
            rows = self.db.fetchall(
                "SELECT * FROM llm_prompts ORDER BY prompt_code, version DESC"
            )
        for r in rows:
            r["is_active"] = bool(r["is_active"])
        return rows

    # ---------- Agent Model Config & A/B Test ----------
    def get_agent_config(self, agent_code: str) -> dict[str, Any]:
        row = self.db.fetchone(
            "SELECT * FROM llm_agent_configs WHERE agent_code = ?",
            (agent_code,),
        )
        if not row:
            return {
                "agent_code": agent_code,
                "primary_model": self.settings.llm_default_model,
                "fallback_models": [self.settings.llm_fallback_model, "local-heuristic-v1"],
                "temperature": 0.2,
                "max_tokens": 2048,
                "ab_enabled": False,
                "ab_variant_model": "",
                "ab_traffic_ratio": 0.0,
                "prompt_code": f"{agent_code}_default",
                "updated_at": utc_now_iso(),
            }
        return {
            "agent_code": row["agent_code"],
            "primary_model": row["primary_model"],
            "fallback_models": from_json(row["fallback_models_json"], []),
            "temperature": float(row["temperature"]),
            "max_tokens": int(row["max_tokens"]),
            "ab_enabled": bool(row["ab_enabled"]),
            "ab_variant_model": row["ab_variant_model"],
            "ab_traffic_ratio": float(row["ab_traffic_ratio"]),
            "prompt_code": row["prompt_code"],
            "updated_at": row["updated_at"],
        }

    def list_agent_configs(self) -> list[dict[str, Any]]:
        rows = self.db.fetchall("SELECT * FROM llm_agent_configs ORDER BY agent_code")
        return [
            {
                "agent_code": r["agent_code"],
                "primary_model": r["primary_model"],
                "fallback_models": from_json(r["fallback_models_json"], []),
                "temperature": float(r["temperature"]),
                "max_tokens": int(r["max_tokens"]),
                "ab_enabled": bool(r["ab_enabled"]),
                "ab_variant_model": r["ab_variant_model"],
                "ab_traffic_ratio": float(r["ab_traffic_ratio"]),
                "prompt_code": r["prompt_code"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def update_agent_config(
        self,
        agent_code: str,
        primary_model: str,
        fallback_models: list[str] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 2048,
        ab_enabled: bool = False,
        ab_variant_model: str = "",
        ab_traffic_ratio: float = 0.0,
        prompt_code: str = "",
    ) -> dict[str, Any]:
        now = utc_now_iso()
        existing = self.get_agent_config(agent_code)
        eff_prompt = prompt_code or existing.get("prompt_code") or f"{agent_code}_default"
        fb = fallback_models if fallback_models is not None else existing.get("fallback_models", [])
        ratio = max(0.0, min(1.0, float(ab_traffic_ratio)))
        self.db.execute(
            """
            INSERT INTO llm_agent_configs
                (agent_code, primary_model, fallback_models_json, temperature, max_tokens,
                 ab_enabled, ab_variant_model, ab_traffic_ratio, prompt_code, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(agent_code) DO UPDATE SET
                primary_model = excluded.primary_model,
                fallback_models_json = excluded.fallback_models_json,
                temperature = excluded.temperature,
                max_tokens = excluded.max_tokens,
                ab_enabled = excluded.ab_enabled,
                ab_variant_model = excluded.ab_variant_model,
                ab_traffic_ratio = excluded.ab_traffic_ratio,
                prompt_code = excluded.prompt_code,
                updated_at = excluded.updated_at
            """,
            (
                agent_code,
                primary_model,
                to_json(fb),
                float(temperature),
                int(max_tokens),
                1 if ab_enabled else 0,
                ab_variant_model,
                ratio,
                eff_prompt,
                now,
            ),
        )
        return self.get_agent_config(agent_code)

    # ---------- Execution with A/B Test, Fallback & Tracing ----------
    def complete(
        self,
        agent_code: str,
        user_prompt: str,
        system_prompt: str | None = None,
        prompt_code: str | None = None,
        task_id: str | None = None,
        force_model: str | None = None,
        simulate_failure_models: set[str] | None = None,
        ab_seed: str | None = None,
    ) -> dict[str, Any]:
        cfg = self.get_agent_config(agent_code)
        eff_prompt_code = prompt_code or cfg.get("prompt_code") or f"{agent_code}_default"
        prompt_row = self.get_prompt(eff_prompt_code)
        eff_system = system_prompt or (prompt_row["system_prompt"] if prompt_row else f"You are {agent_code} agent.")
        prompt_version = int(prompt_row["version"]) if prompt_row else 1

        # Determine A/B variant
        ab_variant = "A"
        requested_model = force_model or cfg["primary_model"]
        if not force_model and cfg["ab_enabled"] and cfg["ab_variant_model"] and cfg["ab_traffic_ratio"] > 0:
            if ab_seed is not None:
                bucket = int(hashlib.sha256(ab_seed.encode("utf-8")).hexdigest()[:8], 16) / 0xFFFFFFFF
            else:
                bucket = random.random()
            if bucket < cfg["ab_traffic_ratio"]:
                ab_variant = "B"
                requested_model = cfg["ab_variant_model"]

        candidate_models: list[str] = [requested_model]
        for fb in cfg.get("fallback_models", []):
            if fb and fb not in candidate_models:
                candidate_models.append(fb)
        if "local-heuristic-v1" not in candidate_models:
            candidate_models.append("local-heuristic-v1")

        last_error = ""
        used_model = requested_model
        fallback_used = False
        content = ""
        t0 = time.perf_counter()

        for idx, model in enumerate(candidate_models):
            try:
                if simulate_failure_models and model in simulate_failure_models:
                    raise RuntimeError(f"Simulated provider failure for model '{model}'")
                content = self._invoke_model(
                    model=model,
                    agent_code=agent_code,
                    system_prompt=eff_system,
                    user_prompt=user_prompt,
                    temperature=cfg["temperature"],
                    max_tokens=cfg["max_tokens"],
                )
                used_model = model
                fallback_used = idx > 0
                break
            except Exception as exc:
                last_error = str(exc)
                continue
        else:
            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            self._record_trace(
                task_id=task_id,
                agent_code=agent_code,
                prompt_code=eff_prompt_code,
                prompt_version=prompt_version,
                model=requested_model,
                requested_model=requested_model,
                fallback_used=True,
                ab_variant=ab_variant,
                input_tokens=_estimate_tokens(eff_system + "\n" + user_prompt),
                output_tokens=0,
                latency_ms=latency_ms,
                status="error",
                error=last_error,
                request_preview=user_prompt[:300],
                response_preview="",
            )
            raise RuntimeError(f"All LLM models failed for agent '{agent_code}': {last_error}")

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        in_tok = _estimate_tokens(eff_system + "\n" + user_prompt)
        out_tok = _estimate_tokens(content)
        cost_usd = _estimate_cost(used_model, in_tok, out_tok)

        trace_id = self._record_trace(
            task_id=task_id,
            agent_code=agent_code,
            prompt_code=eff_prompt_code,
            prompt_version=prompt_version,
            model=used_model,
            requested_model=requested_model,
            fallback_used=fallback_used,
            ab_variant=ab_variant,
            input_tokens=in_tok,
            output_tokens=out_tok,
            latency_ms=latency_ms,
            status="success",
            error=last_error if fallback_used else None,
            request_preview=user_prompt[:300],
            response_preview=content[:300],
        )

        return {
            "trace_id": trace_id,
            "content": content,
            "model": used_model,
            "requested_model": requested_model,
            "fallback_used": fallback_used,
            "ab_variant": ab_variant,
            "prompt_code": eff_prompt_code,
            "prompt_version": prompt_version,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "cost_usd": cost_usd,
            "latency_ms": latency_ms,
        }

    def _invoke_model(
        self,
        model: str,
        agent_code: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        max_tokens: int,
    ) -> str:
        # Local deterministic models run completely offline with rich domain heuristics
        if model.startswith("local-heuristic"):
            return self._local_heuristic_complete(agent_code, system_prompt, user_prompt, model)

        api_key = self.settings.llm_api_key
        if not api_key:
            raise RuntimeError(
                f"Model '{model}' requires DEVSTUDIO_LLM_API_KEY (falling back to next model)"
            )

        url = self.settings.llm_base_url.rstrip("/") + "/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "temperature": 0.6 if model == "kimi-k2.6" else temperature,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if model == "kimi-k2.6":
            payload["thinking"] = {"type": "disabled"}
        with httpx.Client(timeout=self.settings.llm_timeout_seconds) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"]

    def _local_heuristic_complete(
        self,
        agent_code: str,
        system_prompt: str,
        user_prompt: str,
        model: str,
    ) -> str:
        """Deterministic domain-aware synthesis when running offline without external API keys."""
        if agent_code == "reranker":
            # Parse candidate chunk_ids and score by query term overlap
            q_match = re.search(r"Query:\s*(.+)", user_prompt)
            query = q_match.group(1).strip().lower() if q_match else ""
            q_terms = set(re.findall(r"[a-zA-Z0-9_]+|[\u4e00-\u9fff]", query))
            candidates = re.findall(r"\[CHUNK:([^\]]+)\]\s*(.+?)(?=\n\[CHUNK:|\Z)", user_prompt, re.S)
            scored = []
            for cid, text in candidates:
                t_terms = set(re.findall(r"[a-zA-Z0-9_]+|[\u4e00-\u9fff]", text.lower()))
                overlap = len(q_terms & t_terms) / max(1, len(q_terms))
                scored.append({"chunk_id": cid.strip(), "score": round(min(1.0, 0.25 + overlap * 0.75), 4)})
            scored.sort(key=lambda x: x["score"], reverse=True)
            return json.dumps(scored, ensure_ascii=False)

        if agent_code == "memory":
            # Extract bullet/rule/preference sentences as JSON candidates
            lines = [ln.strip(" -*\t") for ln in user_prompt.splitlines() if len(ln.strip()) > 10]
            candidates = []
            for ln in lines[:8]:
                low = ln.lower()
                if any(k in low for k in ["must", "never", "always", "规范", "必须", "禁止", "架构决策", "adr"]):
                    cat = "stable_rule"
                elif any(k in low for k in ["prefer", "偏好", "习惯", "默认用", "like to"]):
                    cat = "preference"
                else:
                    continue
                candidates.append({"category": cat, "content": ln, "quality_score": 0.82})
            return json.dumps(candidates, ensure_ascii=False)

        if agent_code == "skill_runner":
            return (
                f"[Prompt Skill Result via {model}]\n"
                f"Executed safely in prompt-only mode (no external code run).\n"
                f"Summary of input analysis:\n{user_prompt[:600]}"
            )

        if agent_code == "coach":
            snippet = user_prompt[:500].strip()
            return (
                "### 项目陪练回答\n\n"
                "基于当前仓库结构、受控 RAG 证据与团队记忆，以下是针对你问题的系统化解答：\n\n"
                f"1. **核心上下文定位**：已结合检索到的模块说明与代码片段进行分析。\n"
                f"2. **阅读建议**：优先沿着入口路由 -> 运行时编排 -> 持久化存储的主链路跟读。\n"
                f"3. **自测追问**：你能说明该模块在异常回退或人工审核暂停时，状态是如何持久化并恢复的吗？\n\n"
                f"> 参考上下文摘要：{snippet[:240]}..."
            )

        # Generic structured synthesis for planner/analyzer/reviewer/supervisor/reporter/rag
        summary_lines = [ln.strip() for ln in user_prompt.splitlines() if ln.strip()][:8]
        joined = "\n".join(f"- {ln[:160]}" for ln in summary_lines)
        return (
            f"[{agent_code.upper()} Synthesis | {model}]\n"
            f"Key observed signals:\n{joined}\n"
            f"Recommendation: Prioritize test coverage on high-fan-in modules, keep strict approval gates active, "
            f"and archive verified governance findings into project RAG."
        )

    def _record_trace(
        self,
        task_id: str | None,
        agent_code: str,
        prompt_code: str,
        prompt_version: int,
        model: str,
        requested_model: str,
        fallback_used: bool,
        ab_variant: str,
        input_tokens: int,
        output_tokens: int,
        latency_ms: float,
        status: str,
        error: str | None,
        request_preview: str,
        response_preview: str,
    ) -> str:
        tid = new_id("trc")
        cost = _estimate_cost(model, input_tokens, output_tokens)
        self.db.execute(
            """
            INSERT INTO llm_traces
                (id, task_id, agent_code, prompt_code, prompt_version, model, requested_model,
                 fallback_used, ab_variant, input_tokens, output_tokens, cost_usd, latency_ms,
                 status, error, request_preview, response_preview, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tid,
                task_id,
                agent_code,
                prompt_code,
                prompt_version,
                model,
                requested_model,
                1 if fallback_used else 0,
                ab_variant,
                input_tokens,
                output_tokens,
                cost,
                latency_ms,
                status,
                error,
                request_preview,
                response_preview,
                utc_now_iso(),
            ),
        )
        return tid

    # ---------- Observability & Analytics ----------
    def list_traces(
        self,
        agent_code: str | None = None,
        task_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if agent_code:
            clauses.append("agent_code = ?")
            params.append(agent_code)
        if task_id:
            clauses.append("task_id = ?")
            params.append(task_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        rows = self.db.fetchall(
            f"SELECT * FROM llm_traces {where} ORDER BY created_at DESC LIMIT ?",
            tuple(params),
        )
        for r in rows:
            r["fallback_used"] = bool(r["fallback_used"])
        return rows

    def get_observability_summary(self) -> dict[str, Any]:
        rows = self.db.fetchall("SELECT * FROM llm_traces ORDER BY created_at DESC LIMIT 500")
        total = len(rows)
        if total == 0:
            return {
                "total_calls": 0,
                "success_rate": 1.0,
                "fallback_rate": 0.0,
                "total_tokens": 0,
                "total_cost_usd": 0.0,
                "avg_latency_ms": 0.0,
                "by_agent": {},
                "ab_comparison": {"A": {"calls": 0, "avg_latency_ms": 0.0}, "B": {"calls": 0, "avg_latency_ms": 0.0}},
            }
        success = sum(1 for r in rows if r["status"] == "success")
        fallbacks = sum(1 for r in rows if r["fallback_used"])
        total_tok = sum(int(r["input_tokens"]) + int(r["output_tokens"]) for r in rows)
        total_cost = round(sum(float(r["cost_usd"]) for r in rows), 6)
        avg_lat = round(sum(float(r["latency_ms"]) for r in rows) / total, 2)

        by_agent: dict[str, dict[str, Any]] = {}
        ab: dict[str, list[dict[str, Any]]] = {"A": [], "B": []}
        for r in rows:
            ag = r["agent_code"]
            bucket = by_agent.setdefault(
                ag,
                {"calls": 0, "tokens": 0, "cost_usd": 0.0, "fallbacks": 0, "latencies": []},
            )
            bucket["calls"] += 1
            bucket["tokens"] += int(r["input_tokens"]) + int(r["output_tokens"])
            bucket["cost_usd"] = round(bucket["cost_usd"] + float(r["cost_usd"]), 6)
            bucket["fallbacks"] += 1 if r["fallback_used"] else 0
            bucket["latencies"].append(float(r["latency_ms"]))
            v = r["ab_variant"] if r["ab_variant"] in ab else "A"
            ab[v].append(r)

        for ag, b in by_agent.items():
            b["avg_latency_ms"] = round(sum(b["latencies"]) / max(1, len(b["latencies"])), 2)
            del b["latencies"]

        ab_summary = {}
        for variant, items in ab.items():
            n = len(items)
            ab_summary[variant] = {
                "calls": n,
                "avg_latency_ms": round(sum(float(i["latency_ms"]) for i in items) / n, 2) if n else 0.0,
                "total_cost_usd": round(sum(float(i["cost_usd"]) for i in items), 6),
                "success_rate": round(sum(1 for i in items if i["status"] == "success") / n, 4) if n else 1.0,
            }

        return {
            "total_calls": total,
            "success_rate": round(success / total, 4),
            "fallback_rate": round(fallbacks / total, 4),
            "total_tokens": total_tok,
            "total_cost_usd": total_cost,
            "avg_latency_ms": avg_lat,
            "by_agent": by_agent,
            "ab_comparison": ab_summary,
        }
