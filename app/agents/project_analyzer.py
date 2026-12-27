from __future__ import annotations

import ast
import os
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from app.agents.collaboration import model_info
from app.providers.llm import LLMProvider


SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    "dist",
    "build",
    ".next",
    ".idea",
    "data",
}

EXT_LANGUAGE = {
    ".py": "Python",
    ".ts": "TypeScript",
    ".tsx": "TypeScript/React",
    ".js": "JavaScript",
    ".jsx": "JavaScript/React",
    ".java": "Java",
    ".go": "Go",
    ".rs": "Rust",
    ".md": "Markdown",
    ".sql": "SQL",
    ".yml": "YAML",
    ".yaml": "YAML",
    ".json": "JSON",
    ".sh": "Shell",
    ".css": "CSS",
    ".html": "HTML",
    ".toml": "TOML",
}


class ProjectAnalyzer:
    """Scans a repository to detect tech stack, module responsibilities, dependency coupling, drift & tech debt."""

    def __init__(self, llm_provider: LLMProvider | None = None) -> None:
        self.llm = llm_provider or LLMProvider()

    def analyze(
        self,
        repo_path: str | Path,
        team_standards: list[str] | None = None,
        focus_areas: list[str] | None = None,
        task_id: str | None = None,
        context: str = "",
    ) -> dict[str, Any]:
        root = Path(repo_path).resolve()
        if not root.exists():
            raise FileNotFoundError(f"Repository path does not exist: {root}")

        lang_counter: Counter[str] = Counter()
        modules: dict[str, dict[str, Any]] = {}
        file_metrics: list[dict[str, Any]] = []
        imports_graph: dict[str, set[str]] = defaultdict(set)
        tech_stack: set[str] = set()
        todo_count = 0
        total_loc = 0
        total_files = 0

        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
            rel_dir = Path(dirpath).relative_to(root)
            top_mod = rel_dir.parts[0] if rel_dir.parts else "(root)"
            if top_mod == "app" and len(rel_dir.parts) >= 2:
                mod_key = f"app/{rel_dir.parts[1]}"
            elif top_mod == "web" and len(rel_dir.parts) >= 2:
                mod_key = f"web/{rel_dir.parts[1]}"
            else:
                mod_key = top_mod

            mod_entry = modules.setdefault(
                mod_key,
                {"module": mod_key, "files": 0, "loc": 0, "languages": Counter(), "sample_files": []},
            )

            for fname in sorted(filenames):
                fpath = Path(dirpath) / fname
                ext = fpath.suffix.lower()
                if fname == "Dockerfile":
                    tech_stack.add("Docker")
                if fname == "pyproject.toml":
                    tech_stack.add("Python/pyproject")
                if fname == "package.json":
                    tech_stack.add("Node.js/npm")

                if ext not in EXT_LANGUAGE:
                    continue
                total_files += 1
                lang = EXT_LANGUAGE[ext]
                lang_counter[lang] += 1
                mod_entry["files"] += 1
                mod_entry["languages"][lang] += 1
                rel_file = str(fpath.relative_to(root)).replace("\\", "/")
                if len(mod_entry["sample_files"]) < 6:
                    mod_entry["sample_files"].append(rel_file)

                try:
                    text = fpath.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue

                lines = text.splitlines()
                loc = len(lines)
                total_loc += loc
                mod_entry["loc"] += loc
                todos = len(re.findall(r"\b(TODO|FIXME|HACK|XXX)\b", text))
                todo_count += todos

                self._detect_frameworks(fname, text, tech_stack)

                if ext == ".py":
                    for dep in self._extract_python_internal_imports(text):
                        if dep != mod_key:
                            imports_graph[mod_key].add(dep)
                elif ext in {".ts", ".tsx", ".js", ".jsx"}:
                    for dep in self._extract_ts_imports(text):
                        if dep != mod_key:
                            imports_graph[mod_key].add(dep)

                file_metrics.append(
                    {"path": rel_file, "module": mod_key, "language": lang, "loc": loc, "todos": todos}
                )

        # Compute fan-in / fan-out & detect circular dependencies
        fan_in: Counter[str] = Counter()
        fan_out: dict[str, int] = {}
        edges: list[dict[str, str]] = []
        for src, targets in imports_graph.items():
            fan_out[src] = len(targets)
            for tgt in sorted(targets):
                fan_in[tgt] += 1
                edges.append({"source": src, "target": tgt})

        cycles = self._find_cycles(imports_graph)

        # Format module summaries
        module_list = []
        for mod_key, data in sorted(modules.items(), key=lambda kv: kv[1]["loc"], reverse=True):
            module_list.append(
                {
                    "module": mod_key,
                    "files": data["files"],
                    "loc": data["loc"],
                    "primary_language": data["languages"].most_common(1)[0][0] if data["languages"] else "Unknown",
                    "fan_in": fan_in.get(mod_key, 0),
                    "fan_out": fan_out.get(mod_key, 0),
                    "sample_files": data["sample_files"],
                }
            )

        # Identify hotspots, risks & tech debt
        large_files = sorted([f for f in file_metrics if f["loc"] >= 350], key=lambda x: x["loc"], reverse=True)[:10]
        high_coupling = [m for m in module_list if m["fan_out"] >= 4 or m["fan_in"] >= 5]
        has_tests = any(m["module"].startswith("tests") or "test" in m["module"] for m in module_list)

        findings: list[dict[str, Any]] = []
        if cycles:
            findings.append(
                {
                    "id": "ARCH-001",
                    "severity": "high",
                    "category": "dependency_cycle",
                    "title": f"Circular module dependency detected ({len(cycles)} cycle(s))",
                    "evidence": [" -> ".join(c) for c in cycles[:5]],
                    "recommendation": "Extract shared interfaces/schemas into a lower-layer package to break cycles.",
                    "priority": "P0",
                }
            )
        for lf in large_files[:5]:
            findings.append(
                {
                    "id": f"DEBT-LOC-{lf['path']}",
                    "severity": "medium",
                    "category": "oversized_module",
                    "title": f"Large file hotspot: {lf['path']} ({lf['loc']} lines)",
                    "evidence": [f"{lf['path']} has {lf['loc']} LOC and {lf['todos']} TODO markers"],
                    "recommendation": "Split cohesive responsibilities into smaller submodules with focused unit tests.",
                    "priority": "P1",
                }
            )
        for hc in high_coupling[:4]:
            findings.append(
                {
                    "id": f"ARCH-COUPLE-{hc['module']}",
                    "severity": "medium",
                    "category": "high_coupling",
                    "title": f"High coupling on module '{hc['module']}' (fan-in={hc['fan_in']}, fan-out={hc['fan_out']})",
                    "evidence": [f"fan-in: {hc['fan_in']}, fan-out: {hc['fan_out']}"],
                    "recommendation": "Introduce facade boundaries or dependency inversion to stabilize callers.",
                    "priority": "P1",
                }
            )
        if not has_tests and total_files > 0:
            findings.append(
                {
                    "id": "GOV-NO-TESTS",
                    "severity": "high",
                    "category": "test_gap",
                    "title": "No automated test directory detected",
                    "evidence": ["Scanned modules do not contain a tests/ directory."],
                    "recommendation": "Add unit and integration test suites covering critical workflows.",
                    "priority": "P0",
                }
            )
        if todo_count >= 5:
            findings.append(
                {
                    "id": "DEBT-TODO",
                    "severity": "low",
                    "category": "deferred_work",
                    "title": f"{todo_count} unresolved TODO/FIXME markers across codebase",
                    "evidence": [f"Total TODO/FIXME/HACK markers: {todo_count}"],
                    "recommendation": "Triage markers into tracked engineering governance issues.",
                    "priority": "P2",
                }
            )

        # Check custom team standards if provided
        standard_checks = []
        for std in team_standards or []:
            matched = self._evaluate_standard(std, module_list, tech_stack, has_tests)
            standard_checks.append(matched)
            if matched["compliant"] is False:
                findings.append(
                    {
                        "id": f"STD-{len(standard_checks)}",
                        "severity": "medium",
                        "category": "standard_drift",
                        "title": f"Potential standard deviation: {std}",
                        "evidence": [matched["notes"]],
                        "recommendation": f"Align architecture with team standard: {std}",
                        "priority": "P1",
                    }
                )

        risk_score = min(
            1.0,
            round(
                0.15
                + 0.25 * len(cycles)
                + 0.1 * len(high_coupling)
                + 0.08 * len(large_files)
                + (0.2 if not has_tests else 0.0),
                2,
            ),
        )

        # LLM synthesis
        prompt = (
            f"Repository: {root.name}\n"
            f"Files: {total_files}, LOC: {total_loc}, Tech Stack: {sorted(tech_stack)}\n"
            f"Top Modules: {[m['module'] for m in module_list[:10]]}\n"
            f"Findings ({len(findings)}): {[f['title'] for f in findings[:8]]}\n"
            f"Focus Areas: {focus_areas or ['architecture', 'coupling', 'tech_debt']}"
        )
        local = (f"扫描 {total_files} 个文件、{len(module_list)} 个模块，发现 {len(cycles)} 条循环依赖、"
                 f"{len(high_coupling)} 个高耦合模块。")
        if high_coupling:
            local += f"优先检查 {high_coupling[0]['module']} 的调用边界。"
        llm_res = self.llm.complete("analyzer", prompt + context, task_id=task_id, local_response=local)

        return {
            "repo_name": root.name,
            "repo_path": str(root),
            "summary": {
                "total_files": total_files,
                "total_loc": total_loc,
                "languages": dict(lang_counter.most_common()),
                "tech_stack": sorted(tech_stack),
                "todo_count": todo_count,
                "module_count": len(module_list),
                "risk_score": risk_score,
            },
            "modules": module_list,
            "dependency_graph": {"edges": edges, "cycles": cycles},
            "hotspots": large_files,
            "standard_checks": standard_checks,
            "findings": findings,
            "llm_synthesis": llm_res["content"],
            **model_info(llm_res),
        }

    def _detect_frameworks(self, fname: str, text: str, stack: set[str]) -> None:
        low = text[:4000].lower()
        if "fastapi" in low:
            stack.add("FastAPI")
        if "langgraph" in low:
            stack.add("LangGraph")
        if "pydantic" in low:
            stack.add("Pydantic")
        if "tiktoken" in low:
            stack.add("tiktoken")
        if "pgvector" in low or "psycopg" in low:
            stack.add("PostgreSQL/pgvector")
        if "sqlite3" in low:
            stack.add("SQLite")
        if "pytest" in low:
            stack.add("Pytest")
        if fname == "package.json":
            if '"react"' in low:
                stack.add("React")
            if '"vite"' in low:
                stack.add("Vite")
            if '"typescript"' in low:
                stack.add("TypeScript")
            if '"tailwindcss"' in low:
                stack.add("Tailwind CSS")

    def _extract_python_internal_imports(self, text: str) -> set[str]:
        deps: set[str] = set()
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return deps
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("app."):
                parts = node.module.split(".")
                if len(parts) >= 2:
                    deps.add(f"app/{parts[1]}")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("app."):
                        parts = alias.name.split(".")
                        if len(parts) >= 2:
                            deps.add(f"app/{parts[1]}")
        return deps

    def _extract_ts_imports(self, text: str) -> set[str]:
        deps: set[str] = set()
        for m in re.finditer(r"from\s+['\"](\.\.?/[^'\"]+)['\"]", text):
            raw = m.group(1)
            parts = [p for p in raw.split("/") if p not in {".", ".."}]
            if parts:
                deps.add(f"web/{parts[0]}")
        return deps

    def _find_cycles(self, graph: dict[str, set[str]]) -> list[list[str]]:
        visited: set[str] = set()
        in_stack: set[str] = set()
        path: list[str] = []
        cycles: list[list[str]] = []

        def dfs(node: str) -> None:
            visited.add(node)
            in_stack.add(node)
            path.append(node)
            for nxt in sorted(graph.get(node, set())):
                if nxt not in visited:
                    dfs(nxt)
                elif nxt in in_stack:
                    idx = path.index(nxt)
                    cyc = path[idx:] + [nxt]
                    if cyc not in cycles:
                        cycles.append(cyc)
            path.pop()
            in_stack.remove(node)

        for n in sorted(graph.keys()):
            if n not in visited:
                dfs(n)
        return cycles

    def _evaluate_standard(
        self,
        standard: str,
        modules: list[dict[str, Any]],
        tech_stack: set[str],
        has_tests: bool,
    ) -> dict[str, Any]:
        low = standard.lower()
        mod_names = {m["module"] for m in modules}
        if "test" in low or "测试" in low:
            return {
                "standard": standard,
                "compliant": has_tests,
                "notes": "Test suite detected." if has_tests else "No tests/ module found.",
            }
        if "docs" in low or "文档" in low:
            ok = "docs" in mod_names or "(root)" in mod_names
            return {"standard": standard, "compliant": ok, "notes": "Documentation present." if ok else "Missing docs/."}
        if "sandbox" in low or "沙箱" in low:
            ok = "app/skills" in mod_names or "Docker" in tech_stack
            return {"standard": standard, "compliant": ok, "notes": "Sandbox module present." if ok else "No sandbox layer."}
        return {"standard": standard, "compliant": None, "notes": "No matching structural rule; standard was not evaluated."}
