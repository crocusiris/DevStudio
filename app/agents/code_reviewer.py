from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.agents.collaboration import ReviewOpinion, control_json, model_info
from app.providers.llm import LLMProvider


CREDENTIAL_PATTERN = r"""(api_key|secret_key|password|token)\s*=\s*['"][A-Za-z0-9_\-]{12,}['"]"""


RULE_PATTERNS: list[dict[str, str]] = [
    {
        "id": "SEC-SECRET",
        "severity": "critical",
        "pattern": CREDENTIAL_PATTERN,
        "title": "Hardcoded credential or API key detected in diff",
        "recommendation": "请将密钥移回环境变量或密钥管理服务。",
    },
    {
        "id": "SEC-EXEC",
        "severity": "critical",
        "pattern": r"\b(eval|exec)\s*\(|subprocess\.(run|Popen)\([^)]*shell\s*=\s*True",
        "title": "Dangerous dynamic code execution or shell=True invocation",
        "recommendation": "请避免动态执行代码，使用明确的命令参数并关闭 shell 模式。",
    },
    {
        "id": "SEC-SQLI",
        "severity": "high",
        "pattern": r"(execute|executemany)\s*\(\s*f['\"].*(SELECT|INSERT|UPDATE|DELETE)",
        "title": "Potential SQL injection via f-string query interpolation",
        "recommendation": "Use parameterized queries with bound placeholders.",
    },
    {
        "id": "REL-BARE-EXCEPT",
        "severity": "medium",
        "pattern": r"except\s*:\s*$",
        "title": "Bare except clause swallows system interrupts and masks failures",
        "recommendation": "Catch specific exception classes and emit structured logs.",
    },
    {
        "id": "GOV-AUTH-BYPASS",
        "severity": "high",
        "pattern": r"(bypass_auth|skip_approval|disable_acl)\s*=\s*True",
        "title": "Governance/ACL bypass flag detected in added code",
        "recommendation": "Remove bypass flags from production code paths.",
    },
]


class CodeReviewer:
    """PR change risk reviewer combining rule checks, call-chain impact analysis, test gap detection, and LLM review."""

    def __init__(self, llm_provider: LLMProvider | None = None) -> None:
        self.llm = llm_provider or LLMProvider()

    def review(
        self,
        repo_path: str | Path = ".",
        diff_text: str = "",
        base_branch: str = "main",
        target_branch: str = "HEAD",
        task_id: str | None = None,
        context: str = "",
    ) -> dict[str, Any]:
        root = Path(repo_path).resolve()
        effective_diff = diff_text.strip()
        diff_source = "provided_diff"
        diff_error = ""

        if effective_diff:
            parsed_preview = self._parse_unified_diff(effective_diff)
            if not self._diff_is_usable(effective_diff, parsed_preview):
                diff_error = "Provided diff is not a usable unified diff."
        elif not root.exists():
            diff_source = "git_diff"
            diff_error = f"Repository path does not exist: {root}"
        else:
            diff_source = "git_diff"
            effective_diff, diff_error = self._load_git_diff(root, base_branch, target_branch)

        if diff_error:
            return self._unavailable_review(diff_source, diff_error, task_id)

        parsed = self._parse_unified_diff(effective_diff)
        if not parsed["changed_files"] and not parsed["added_lines"] and parsed["removed_count"] == 0:
            return {
                "diff_source": diff_source,
                "diff_error": "",
                "verdict": "NO_CHANGES",
                "risk_score": 0.0,
                "changed_files": [],
                "added_line_count": 0,
                "removed_line_count": 0,
                "changed_symbols": [],
                "impacted_callers": [],
                "test_gaps": [],
                "findings": [],
                "llm_review": "",
                "llm_trace_id": "",
            }
        changed_files = parsed["changed_files"]
        added_lines = parsed["added_lines"]
        changed_symbols = parsed["changed_symbols"]

        # Call-chain impact analysis: search repo for references to changed symbols
        impacted_callers = self._trace_call_chain(root, changed_symbols, exclude_files=set(changed_files))

        # Rule-based risk checks
        findings: list[dict[str, Any]] = []
        for entry in added_lines:
            for rule in RULE_PATTERNS:
                if re.search(rule["pattern"], entry["line"], re.IGNORECASE):
                    findings.append(
                        {
                            "id": rule["id"],
                            "severity": rule["severity"],
                            "file": entry["file"],
                            "line_preview": entry["line"].strip()[:160],
                            "title": rule["title"],
                            "recommendation": rule["recommendation"],
                        }
                    )

        # Blast radius & test gap analysis
        code_files = [
            f
            for f in changed_files
            if f.endswith((".py", ".ts", ".tsx", ".js", ".jsx", ".java", ".go"))
            and "test" not in f.lower()
        ]
        test_files = [f for f in changed_files if "test" in f.lower() or "spec" in f.lower()]
        test_gaps: list[dict[str, str]] = []
        for cf in code_files:
            stem = Path(cf).stem
            matched_test = any(stem.lower() in tf.lower() for tf in test_files)
            if not matched_test:
                test_gaps.append(
                    {
                        "file": cf,
                        "reason": f"Modified source file '{cf}' has no corresponding test change in this PR.",
                        "suggested_test": f"Add unit/regression tests covering changed symbols in {cf}.",
                    }
                )

        if len(changed_files) > 12:
            findings.append(
                {
                    "id": "RISK-BLAST-RADIUS",
                    "severity": "medium",
                    "file": "*",
                    "line_preview": f"{len(changed_files)} files changed",
                    "title": f"Large PR blast radius ({len(changed_files)} files touched)",
                    "recommendation": "Split into smaller, independently verifiable pull requests.",
                }
            )
        if test_gaps and code_files:
            findings.append(
                {
                    "id": "TEST-GAP",
                    "severity": "medium",
                    "file": test_gaps[0]["file"],
                    "line_preview": f"{len(test_gaps)} source file(s) without paired test updates",
                    "title": f"Test coverage gap detected on {len(test_gaps)} modified source file(s)",
                    "recommendation": "Add targeted regression tests for modified functions and edge cases.",
                }
            )
        if len(impacted_callers) >= 4:
            findings.append(
                {
                    "id": "CALLCHAIN-WIDE",
                    "severity": "high",
                    "file": "*",
                    "line_preview": f"{len(impacted_callers)} downstream call-site files impacted",
                    "title": f"High call-chain fan-out ({len(impacted_callers)} caller files reference modified symbols)",
                    "recommendation": "Run integration tests across all impacted callers before merging.",
                }
            )

        # Compute aggregate risk score & auditable verdict
        sev_weights = {"critical": 0.45, "high": 0.25, "medium": 0.12, "low": 0.05}
        risk_score = min(1.0, round(sum(sev_weights.get(f["severity"], 0.05) for f in findings), 2))
        has_critical = any(f["severity"] == "critical" for f in findings)
        has_high = any(f["severity"] == "high" for f in findings)

        if has_critical:
            verdict = "BLOCK_REQUIRES_APPROVAL"
        elif has_high or risk_score >= 0.5:
            verdict = "REQUEST_CHANGES"
        elif findings:
            verdict = "APPROVE_WITH_COMMENTS"
        else:
            verdict = "APPROVE"

        # Keep the original patch for deterministic checks. Do not relay detected
        # credential literals to a model or to the subsequent handoff.
        preview = re.sub(CREDENTIAL_PATTERN, r"\1='[redacted]'", effective_diff, flags=re.IGNORECASE)
        prompt = (
            f"Diff source: {diff_source}\n"
            f"Changed files ({len(changed_files)}): {changed_files[:15]}\n"
            f"Changed symbols: {changed_symbols[:15]}\n"
            f"Impacted callers ({len(impacted_callers)}): {[c['file'] for c in impacted_callers[:10]]}\n"
            f"Rule findings ({len(findings)}): {[f['title'] for f in findings[:10]]}\n"
            f"Test gaps: {[g['file'] for g in test_gaps[:8]]}\n"
            f"Diff preview:\n{preview[:1600]}"
        )
        if context:
            prompt += context + (
                '\n以 JSON 返回 {"summary":"审查结论及证据","request_approval":false}。'
                "若有规则未发现但需人工确认的风险，说明依据并将 request_approval 设为 true。"
            )
        local = (f"检查 {len(changed_files)} 个文件，定位 {len(impacted_callers)} 个潜在调用方，"
                 f"{len(test_gaps)} 个源文件缺少对应测试改动。")
        if findings:
            local += " 触发规则 " + "、".join(dict.fromkeys(f["id"] for f in findings)) + "。"
        llm_res = self.llm.complete("reviewer", prompt, task_id=task_id, local_response=local)
        try:
            opinion = ReviewOpinion.model_validate_json(control_json(llm_res["content"]))
        except ValidationError:
            # Unstructured text is advisory and cannot control the policy gate.
            opinion = ReviewOpinion(summary=llm_res["content"].strip()[:4000] or "未收到审查意见。")

        return {
            "diff_source": diff_source,
            "diff_error": "",
            "verdict": "BLOCK_REQUIRES_APPROVAL" if opinion.request_approval else verdict,
            "rule_verdict": verdict,
            "risk_score": risk_score,
            "changed_files": changed_files,
            "added_line_count": len(added_lines),
            "removed_line_count": parsed["removed_count"],
            "changed_symbols": changed_symbols,
            "impacted_callers": impacted_callers,
            "test_gaps": test_gaps,
            "findings": findings,
            "llm_review": opinion.summary,
            "model_requests_approval": opinion.request_approval,
            **model_info(llm_res),
        }

    def _unavailable_review(self, diff_source: str, diff_error: str, task_id: str | None) -> dict[str, Any]:
        return {
            "diff_source": diff_source,
            "diff_error": diff_error,
            "verdict": "UNAVAILABLE",
            "risk_score": 0.0,
            "changed_files": [],
            "added_line_count": 0,
            "removed_line_count": 0,
            "changed_symbols": [],
            "impacted_callers": [],
            "test_gaps": [],
            "findings": [],
            "llm_review": "",
            "llm_trace_id": "",
        }

    def _diff_is_usable(self, diff_text: str, parsed: dict[str, Any]) -> bool:
        if not parsed["changed_files"]:
            return False
        return "@@" in diff_text or bool(parsed["added_lines"]) or parsed["removed_count"] > 0

    def _load_git_diff(self, root: Path, base_branch: str, target_branch: str) -> tuple[str, str]:
        if any(not ref.strip() or ref.startswith("-") or ".." in ref for ref in (base_branch, target_branch)):
            return "", "Git diff requires two individual branch names or commit IDs"
        try:
            proc = subprocess.run(
                ["git", "-C", str(root), "diff", f"{base_branch}...{target_branch}", "--"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except Exception as exc:
            return "", f"Git diff failed: {exc}"
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "git diff failed").strip()
            return "", detail
        return proc.stdout, ""

    def _parse_unified_diff(self, diff_text: str) -> dict[str, Any]:
        changed_files: list[str] = []
        added_lines: list[dict[str, str]] = []
        changed_symbols: list[str] = []
        removed_count = 0
        current_file = "unknown"

        for line in diff_text.splitlines():
            if line.startswith("--- a/"):
                current_file = line[6:].strip()
            elif line.startswith("+++ /dev/null"):
                if current_file != "unknown" and current_file not in changed_files:
                    changed_files.append(current_file)
            elif line.startswith("+++ b/"):
                current_file = line[6:].strip()
                if current_file not in changed_files:
                    changed_files.append(current_file)
            elif line.startswith("diff --git "):
                m = re.search(r" b/(.+)$", line)
                if m:
                    current_file = m.group(1).strip()
                    if current_file not in changed_files:
                        changed_files.append(current_file)
            elif line.startswith("@@"):
                # Extract hunk header context symbol if present
                ctx_m = re.search(r"@@.*@@\s*(?:def|class|function|async def|public|private)?\s*([A-Za-z_][A-Za-z0-9_]*)", line)
                if ctx_m and ctx_m.group(1) not in changed_symbols:
                    changed_symbols.append(ctx_m.group(1))
            elif line.startswith("+") and not line.startswith("+++"):
                content = line[1:]
                added_lines.append({"file": current_file, "line": content})
                sym_m = re.search(
                    r"\b(?:def|async\s+def|class|function|interface|const)\s+([A-Za-z_][A-Za-z0-9_]{2,})",
                    content,
                )
                if sym_m and sym_m.group(1) not in changed_symbols:
                    changed_symbols.append(sym_m.group(1))
            elif line.startswith("-") and not line.startswith("---"):
                removed_count += 1

        return {
            "changed_files": changed_files,
            "added_lines": added_lines,
            "removed_count": removed_count,
            "changed_symbols": changed_symbols,
        }

    def _trace_call_chain(
        self,
        root: Path,
        symbols: list[str],
        exclude_files: set[str],
    ) -> list[dict[str, Any]]:
        if not symbols or not root.exists():
            return []
        skip = {".git", ".venv", "venv", "node_modules", "__pycache__", "dist", "data"}
        callers: list[dict[str, Any]] = []
        target_syms = [s for s in symbols if len(s) >= 3][:12]
        if not target_syms:
            return []
        pattern = re.compile(r"\b(" + "|".join(re.escape(s) for s in target_syms) + r")\b")

        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in skip]
            for fname in filenames:
                if not fname.endswith((".py", ".ts", ".tsx", ".js", ".java")):
                    continue
                fpath = Path(dirpath) / fname
                rel = str(fpath.relative_to(root)).replace("\\", "/")
                if rel in exclude_files:
                    continue
                try:
                    text = fpath.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                matches = sorted(set(pattern.findall(text)))
                if matches:
                    callers.append({"file": rel, "referenced_symbols": matches})
                if len(callers) >= 25:
                    return callers
        return callers
