from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

from app.persistence.db import Database, from_json, get_db, new_id, to_json, utc_now_iso
from app.providers.llm_protocols import split_route
from app.skills.approvals import ApprovalService
from app.skills.contracts import validate_payload_against_schema, validate_skill_contract
from app.skills.permissions import compute_risk_level
from app.skills.sandbox import SkillSandboxError, SkillSandboxRunner

class SkillRegistry:
    def __init__(
        self,
        db: Database | None = None,
        llm_provider: Any | None = None,
        rag_service: Any | None = None,
        mcp_service: Any | None = None,
    ) -> None:
        self.db = db or get_db()
        self.llm_provider = llm_provider
        self.rag_service = rag_service
        self.mcp_service = mcp_service
        self.approvals = ApprovalService(self.db)
        self.sandbox = SkillSandboxRunner(llm_provider=llm_provider)
        self._builtin_handlers: dict[str, Callable[[dict, dict], dict]] = {
            "echo": lambda _skill, inputs: {"result": inputs, "mode": "builtin"},
        }

    def register_builtin_handler(self, name: str, handler: Callable[[dict, dict], dict]) -> None:
        self._builtin_handlers[name] = handler

    def register_skill(self, spec: dict, changelog: str = "") -> dict:
        valid, errors = validate_skill_contract(spec)
        if not valid:
            raise ValueError("Invalid skill contract: " + "; ".join(errors))
        normalized = self._normalize_spec(spec)
        existing = self.db.fetchone("SELECT created_at FROM skills WHERE skill_code = ?", (spec["skill_code"],))
        now = utc_now_iso()
        created_at = existing["created_at"] if existing else now
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO skills
                    (skill_code, name, description, version, execution_type, permissions_json,
                     risk_level, input_schema_json, output_schema_json, dependencies_json,
                     entrypoint, prompt_instructions, package_path, source_package_id,
                     test_cases_json, enabled, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(skill_code) DO UPDATE SET
                    name = excluded.name,
                    description = excluded.description,
                    version = excluded.version,
                    execution_type = excluded.execution_type,
                    permissions_json = excluded.permissions_json,
                    risk_level = excluded.risk_level,
                    input_schema_json = excluded.input_schema_json,
                    output_schema_json = excluded.output_schema_json,
                    dependencies_json = excluded.dependencies_json,
                    entrypoint = excluded.entrypoint,
                    prompt_instructions = excluded.prompt_instructions,
                    package_path = excluded.package_path,
                    source_package_id = excluded.source_package_id,
                    test_cases_json = excluded.test_cases_json,
                    enabled = excluded.enabled,
                    updated_at = excluded.updated_at
                """,
                (
                    normalized["skill_code"],
                    normalized["name"],
                    normalized["description"],
                    normalized["version"],
                    normalized["execution_type"],
                    to_json(normalized["permissions"]),
                    normalized["risk_level"],
                    to_json(normalized["input_schema"]),
                    to_json(normalized["output_schema"]),
                    to_json(normalized["dependencies"]),
                    normalized["entrypoint"],
                    normalized["prompt_instructions"],
                    normalized["package_path"],
                    normalized["source_package_id"],
                    to_json(normalized["test_cases"]),
                    1 if normalized["enabled"] else 0,
                    created_at,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO skill_versions (id, skill_code, version, snapshot_json, changelog, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    new_id("skv"),
                    normalized["skill_code"],
                    normalized["version"],
                    to_json(normalized),
                    changelog,
                    now,
                ),
            )
        skill = self.get_skill(normalized["skill_code"])
        if skill is None:
            raise RuntimeError(f"Skill '{normalized['skill_code']}' could not be loaded after registration")
        return skill

    def list_skills(self) -> list[dict]:
        rows = self.db.fetchall("SELECT * FROM skills ORDER BY name, skill_code")
        return [self._with_approval_status(self._format_skill(row)) for row in rows]

    def get_skill(self, skill_code: str) -> dict | None:
        row = self.db.fetchone("SELECT * FROM skills WHERE skill_code = ?", (skill_code,))
        if not row:
            return None
        skill = self._with_approval_status(self._format_skill(row))
        version_row = self.db.fetchone(
            "SELECT COUNT(*) AS count FROM skill_versions WHERE skill_code = ?",
            (skill_code,),
        )
        skill["versions_count"] = int((version_row or {}).get("count") or 0)
        skill["approval_records"] = self.approvals.list_approvals(skill_code)
        return skill

    def list_versions(self, skill_code: str) -> list[dict]:
        rows = self.db.fetchall(
            """
            SELECT * FROM skill_versions WHERE skill_code = ?
            ORDER BY created_at DESC, rowid DESC
            """,
            (skill_code,),
        )
        return [
            {
                "id": row["id"],
                "skill_code": row["skill_code"],
                "version": row["version"],
                "snapshot": from_json(row["snapshot_json"], {}),
                "changelog": row["changelog"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def diff_versions(self, skill_code: str, from_version: str, to_version: str) -> dict:
        before = self._get_version(skill_code, from_version)
        after = self._get_version(skill_code, to_version)
        fields = sorted(set(before) | set(after))
        changes = [
            {"field": field, "before": before.get(field), "after": after.get(field)}
            for field in fields
            if before.get(field) != after.get(field)
        ]
        return {"from_version": from_version, "to_version": to_version, "changes": changes}

    def rollback_skill(self, skill_code: str, target_version: str, reason: str = "") -> dict:
        snapshot = self._get_version(skill_code, target_version)
        changelog = f"Rollback to {target_version}"
        if reason:
            changelog += f": {reason}"
        return self.register_skill(snapshot, changelog=changelog)

    def check_dependencies(self, skill_code: str) -> dict:
        skill = self.get_skill(skill_code)
        if not skill:
            raise ValueError(f"Skill '{skill_code}' not found")
        dependencies = skill.get("dependencies") or {}
        available = {
            "mcp_tools": self._available_mcp_tools(),
            "rag_collections": self._available_rag_collections(),
            "prompt_codes": self._available_prompt_codes(),
            "llm_models": self._available_llm_models(),
        }
        checks: dict[str, dict[str, bool]] = {}
        missing: list[str] = []
        singular = {
            "mcp_tools": "mcp_tool",
            "rag_collections": "rag_collection",
            "prompt_codes": "prompt_code",
            "llm_models": "llm_model",
        }
        for dependency_type, available_values in available.items():
            required = dependencies.get(dependency_type) or []
            if not isinstance(required, list):
                required = [required]
            checks[dependency_type] = {}
            for value in required:
                present = value in available_values
                checks[dependency_type][str(value)] = present
                if not present:
                    missing.append(f"{singular[dependency_type]}:{value}")
        return {"satisfied": not missing, "missing": missing, "checks": checks}

    def invoke_skill(
        self,
        skill_code: str,
        agent_code: str,
        inputs: dict,
        task_id: str | None = None,
        bypass_approval_for_test: bool = False,
        sandbox_override: str | None = None,
    ) -> dict:
        execution_id = new_id("ske")
        started = time.perf_counter()
        sandbox_mode = sandbox_override or "local"
        stdout = ""
        stderr = ""
        docker_command_preview: list[str] = []
        try:
            skill = self.get_skill(skill_code)
            if not skill:
                raise ValueError(f"Skill '{skill_code}' not found")
            if not skill["enabled"]:
                raise ValueError(f"Skill '{skill_code}' is disabled")
            if skill["execution_type"] == "prompt":
                sandbox_mode = "prompt_only"
            elif skill["execution_type"] == "code":
                sandbox_mode = sandbox_override or self.sandbox.settings.skill_sandbox
            if not bypass_approval_for_test and not self.approvals.is_approved(skill_code, agent_code):
                raise PermissionError(
                    f"Skill '{skill_code}' is not approved for agent_code '{agent_code}' "
                    f"(approval_key={skill_code}:{agent_code})"
                )
            valid, errors = validate_payload_against_schema(inputs, skill["input_schema"])
            if not valid:
                raise ValueError("Invalid skill input: " + "; ".join(errors))
            dependencies = self.check_dependencies(skill_code)
            if not dependencies["satisfied"]:
                raise ValueError(
                    f"Skill '{skill_code}' has missing dependencies: {', '.join(dependencies['missing'])}"
                )

            if skill["execution_type"] == "prompt":
                result = self.sandbox.execute_prompt_skill(skill, inputs, task_id=task_id)
            elif skill["execution_type"] == "code":
                result = self.sandbox.execute_code_skill(skill, inputs, sandbox_override=sandbox_override)
            else:
                result = self._execute_builtin(skill, inputs, started)
            output = result.get("output", {})
            valid, errors = validate_payload_against_schema(output, skill["output_schema"])
            if not valid:
                raise ValueError("Invalid skill output: " + "; ".join(errors))
            stdout = result.get("stdout", "")
            stderr = result.get("stderr", "")
            sandbox_mode = result.get("sandbox_mode", sandbox_mode)
            docker_command_preview = list(result.get("docker_command_preview") or [])
            duration = float(result.get("duration_ms") or (time.perf_counter() - started) * 1000.0)
            self._record_execution(
                execution_id=execution_id,
                skill_code=skill_code,
                agent_code=agent_code,
                task_id=task_id,
                sandbox_mode=sandbox_mode,
                status="success",
                inputs=inputs,
                output=output,
                stdout=stdout,
                stderr=stderr,
                duration_ms=duration,
                error=None,
            )
            return {
                "execution_id": execution_id,
                "skill_code": skill_code,
                "agent_code": agent_code,
                "sandbox_mode": sandbox_mode,
                "status": "success",
                "output": output,
                "stdout": stdout,
                "stderr": stderr,
                "docker_command_preview": docker_command_preview,
                "duration_ms": duration,
            }
        except Exception as exc:
            if isinstance(exc, SkillSandboxError):
                stdout = exc.stdout
                stderr = exc.stderr
                sandbox_mode = exc.sandbox_mode
                duration = exc.duration_ms
            else:
                duration = (time.perf_counter() - started) * 1000.0
            self._record_execution(
                execution_id=execution_id,
                skill_code=skill_code,
                agent_code=agent_code,
                task_id=task_id,
                sandbox_mode=sandbox_mode,
                status="failed",
                inputs=inputs,
                output={},
                stdout=stdout,
                stderr=stderr,
                duration_ms=duration,
                error=str(exc),
            )
            raise

    def run_test_cases(self, skill_code: str) -> dict:
        skill = self.get_skill(skill_code)
        if not skill:
            raise ValueError(f"Skill '{skill_code}' not found")
        results: list[dict] = []
        for index, test_case in enumerate(skill.get("test_cases") or []):
            name = test_case.get("name") or f"test_{index + 1}"
            try:
                execution = self.invoke_skill(
                    skill_code,
                    "skill_console",
                    test_case.get("inputs") or {},
                    bypass_approval_for_test=True,
                )
                output = execution["output"]
                errors: list[str] = []
                expected_keys = test_case.get("expected_keys") or []
                for key in expected_keys:
                    if key not in output:
                        errors.append(f"Missing output key '{key}'")
                if "expected_contains" in test_case and not _output_contains(
                    output, test_case["expected_contains"]
                ):
                    errors.append(f"Output does not contain {test_case['expected_contains']!r}")
                results.append(
                    {
                        "name": name,
                        "passed": not errors,
                        "error": "; ".join(errors) or None,
                        "execution_id": execution["execution_id"],
                        "output": output,
                    }
                )
            except Exception as exc:
                results.append({"name": name, "passed": False, "error": str(exc), "output": {}})
        passed_cases = sum(1 for result in results if result["passed"])
        failed_cases = len(results) - passed_cases
        test_run_id = new_id("skt")
        self.db.execute(
            """
            INSERT INTO skill_test_runs
                (id, skill_code, total_cases, passed_cases, failed_cases, results_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                test_run_id,
                skill_code,
                len(results),
                passed_cases,
                failed_cases,
                to_json(results),
                utc_now_iso(),
            ),
        )
        return {
            "test_run_id": test_run_id,
            "skill_code": skill_code,
            "total_cases": len(results),
            "passed_cases": passed_cases,
            "failed_cases": failed_cases,
            "passed": failed_cases == 0,
            "results": results,
        }

    def list_executions(self, skill_code: str | None = None, limit: int = 50) -> list[dict]:
        bounded_limit = max(1, min(int(limit), 500))
        if skill_code is None:
            rows = self.db.fetchall(
                "SELECT * FROM skill_executions ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (bounded_limit,),
            )
        else:
            rows = self.db.fetchall(
                """
                SELECT * FROM skill_executions WHERE skill_code = ?
                ORDER BY created_at DESC, rowid DESC LIMIT ?
                """,
                (skill_code, bounded_limit),
            )
        return [
            {
                **row,
                "input": from_json(row["input_json"], {}),
                "output": from_json(row["output_json"], {}),
            }
            for row in rows
        ]

    def _normalize_spec(self, spec: dict) -> dict:
        return {
            "skill_code": spec["skill_code"],
            "name": spec["name"].strip(),
            "description": str(spec.get("description") or ""),
            "version": spec["version"].strip(),
            "execution_type": spec["execution_type"],
            "permissions": list(spec["permissions"]),
            "risk_level": compute_risk_level(spec["permissions"]),
            "input_schema": spec["input_schema"],
            "output_schema": spec["output_schema"],
            "dependencies": spec.get("dependencies") or {},
            "entrypoint": spec.get("entrypoint") or "",
            "prompt_instructions": spec.get("prompt_instructions") or "",
            "package_path": str(spec.get("package_path") or ""),
            "source_package_id": spec.get("source_package_id"),
            "test_cases": spec.get("test_cases") or [],
            "enabled": bool(spec.get("enabled", True)),
        }

    @staticmethod
    def _format_skill(row: dict) -> dict:
        return {
            "skill_code": row["skill_code"],
            "name": row["name"],
            "description": row["description"],
            "version": row["version"],
            "execution_type": row["execution_type"],
            "permissions": from_json(row["permissions_json"], []),
            "risk_level": row["risk_level"],
            "input_schema": from_json(row["input_schema_json"], {}),
            "output_schema": from_json(row["output_schema_json"], {}),
            "dependencies": from_json(row["dependencies_json"], {}),
            "entrypoint": row["entrypoint"],
            "prompt_instructions": row["prompt_instructions"],
            "package_path": row["package_path"],
            "source_package_id": row["source_package_id"],
            "test_cases": from_json(row["test_cases_json"], []),
            "enabled": bool(row["enabled"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _with_approval_status(self, skill: dict) -> dict:
        statuses = {"skill_console": "pending", "workflow_runner": "pending"}
        rows = self.db.fetchall(
            """
            SELECT agent_code, status FROM skill_approvals
            WHERE skill_code = ? AND agent_code IN ('skill_console', 'workflow_runner')
            """,
            (skill["skill_code"],),
        )
        statuses.update({row["agent_code"]: row["status"] for row in rows})
        skill["approvals"] = statuses
        skill["approval_statuses"] = dict(statuses)
        skill["skill_console_approved"] = statuses["skill_console"] == "approved"
        skill["workflow_runner_approved"] = statuses["workflow_runner"] == "approved"
        return skill

    def _get_version(self, skill_code: str, version: str) -> dict:
        row = self.db.fetchone(
            """
            SELECT snapshot_json FROM skill_versions
            WHERE skill_code = ? AND version = ? ORDER BY created_at DESC, rowid DESC LIMIT 1
            """,
            (skill_code, version),
        )
        if not row:
            raise ValueError(f"Version '{version}' for skill '{skill_code}' not found")
        snapshot = from_json(row["snapshot_json"], {})
        if not snapshot:
            raise ValueError(f"Version '{version}' for skill '{skill_code}' has an invalid snapshot")
        return snapshot

    def _available_mcp_tools(self) -> set[str]:
        if self.mcp_service is None:
            return set()
        try:
            return {tool["tool_name"] for tool in self.mcp_service.list_tools() if tool.get("enabled", True)}
        except Exception:
            return set()

    def _available_rag_collections(self) -> set[str]:
        if self.rag_service is None:
            return set()
        try:
            return {item["collection"] for item in self.rag_service.list_collections()}
        except Exception:
            return set()

    def _available_prompt_codes(self) -> set[str]:
        if self.llm_provider is None:
            return set()
        try:
            return {prompt["prompt_code"] for prompt in self.llm_provider.list_prompts()}
        except Exception:
            return set()

    def _available_llm_models(self) -> set[str]:
        if self.llm_provider is None:
            return set()
        try:
            if hasattr(self.llm_provider, "list_agent_configs"):
                configs = self.llm_provider.list_agent_configs()
            elif hasattr(self.llm_provider, "get_agent_configs"):
                configs = self.llm_provider.get_agent_configs()
            else:
                return set()
            models: set[str] = set()
            for config in configs:
                if config.get("primary_model"):
                    models.add(config["primary_model"])
                models.update(config.get("fallback_models") or [])
                if config.get("ab_variant_model"):
                    models.add(config["ab_variant_model"])
            # Existing plugin manifests declare bare model IDs, independent of transport.
            return models | {split_route(model, "")[1] for model in models}
        except Exception:
            return set()

    def _execute_builtin(self, skill: dict, inputs: dict, started: float) -> dict:
        handler_name = skill.get("builtin_handler") or skill["skill_code"]
        handler = self._builtin_handlers.get(handler_name)
        if handler is None:
            raise ValueError(f"No builtin handler registered for '{handler_name}'")
        return {
            "output": handler(skill, inputs),
            "stdout": "",
            "stderr": "",
            "sandbox_mode": "builtin",
            "duration_ms": round((time.perf_counter() - started) * 1000.0, 2),
        }

    def _record_execution(self, **values: Any) -> None:
        self.db.execute(
            """
            INSERT INTO skill_executions
                (id, skill_code, agent_code, task_id, sandbox_mode, status, input_json,
                 output_json, stdout, stderr, duration_ms, error, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                values["execution_id"],
                values["skill_code"],
                values["agent_code"],
                values["task_id"],
                values["sandbox_mode"],
                values["status"],
                to_json(values["inputs"]),
                to_json(values["output"]),
                values["stdout"],
                values["stderr"],
                values["duration_ms"],
                values["error"],
                utc_now_iso(),
            ),
        )


def _output_contains(output: dict, expected: Any) -> bool:
    if isinstance(expected, dict):
        return all(key in output and _output_contains_value(output[key], value) for key, value in expected.items())
    if isinstance(expected, list):
        return all(_output_contains(output, item) for item in expected)
    if isinstance(expected, str):
        return expected in json.dumps(output, ensure_ascii=False)
    return expected in output.values()


def _output_contains_value(actual: Any, expected: Any) -> bool:
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            key in actual and _output_contains_value(actual[key], value) for key, value in expected.items()
        )
    if isinstance(expected, list):
        return isinstance(actual, list) and all(item in actual for item in expected)
    return actual == expected
