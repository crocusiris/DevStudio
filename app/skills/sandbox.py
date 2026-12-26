from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from app.config import get_settings


class SkillSandboxError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        stdout: str = "",
        stderr: str = "",
        sandbox_mode: str = "local",
        duration_ms: float = 0.0,
    ) -> None:
        super().__init__(message)
        self.stdout = stdout
        self.stderr = stderr
        self.sandbox_mode = sandbox_mode
        self.duration_ms = duration_ms


class SkillSandboxRunner:
    def __init__(self, llm_provider: Any | None = None) -> None:
        self.llm_provider = llm_provider
        self.settings = get_settings()
        self._status_cache: dict[str, Any] | None = None
        self._status_cached_at = 0.0

    def get_sandbox_status(self) -> dict:
        now = time.monotonic()
        if self._status_cache is not None and now - self._status_cached_at < 20:
            return dict(self._status_cache)
        status = self._probe_sandbox_status()
        self._status_cache = status
        self._status_cached_at = now
        return dict(status)

    def _probe_sandbox_status(self) -> dict:
        settings = get_settings()
        docker_binary_available = shutil.which("docker") is not None
        docker_daemon_reachable = False
        docker_version = ""
        docker_image_cached = False
        if docker_binary_available:
            try:
                process = subprocess.run(
                    ["docker", "version", "--format", "{{.Server.Version}}"],
                    capture_output=True,
                    text=True,
                    timeout=2,
                    check=False,
                )
                if process.returncode == 0 and process.stdout.strip():
                    docker_daemon_reachable = True
                    docker_version = process.stdout.strip()
                else:
                    info_proc = subprocess.run(
                        ["docker", "info"],
                        capture_output=True,
                        text=True,
                        timeout=2,
                        check=False,
                    )
                    docker_daemon_reachable = info_proc.returncode == 0
                if docker_daemon_reachable:
                    img_proc = subprocess.run(
                        ["docker", "image", "inspect", settings.skill_docker_image],
                        capture_output=True,
                        text=True,
                        timeout=2,
                        check=False,
                    )
                    docker_image_cached = img_proc.returncode == 0
            except (OSError, subprocess.SubprocessError):
                docker_daemon_reachable = False
        return {
            "configured_mode": settings.skill_sandbox,
            "docker_binary_available": docker_binary_available,
            "docker_daemon_reachable": docker_daemon_reachable,
            "docker_version": docker_version,
            "docker_image": settings.skill_docker_image,
            "docker_image_cached": docker_image_cached,
            "security_constraints": {
                "network": "none",
                "read_only_root": True,
                "read_only_package_mount": True,
                "cap_drop": ["ALL"],
                "no_new_privileges": True,
                "memory_limit": settings.skill_memory_limit,
                "cpu_limit": settings.skill_cpu_limit,
                "pids_limit": settings.skill_pids_limit,
                "timeout_seconds": settings.skill_timeout_seconds,
            },
        }

    def probe_docker_sandbox(self, run_self_test: bool = False) -> dict:
        status = self.get_sandbox_status()
        settings = get_settings()
        sample_command = [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--memory",
            str(settings.skill_memory_limit),
            "--cpus",
            str(settings.skill_cpu_limit),
            "--pids-limit",
            str(settings.skill_pids_limit),
            settings.skill_docker_image,
            "python",
            "-c",
            "import json, os; print(json.dumps({'ok': True, 'uid': os.getuid(), 'read_only_check': True}))",
        ]
        probe_result: dict[str, Any] = {
            "status": status,
            "self_test_requested": run_self_test,
            "self_test_ran": False,
            "self_test_passed": None,
            "command_preview": sample_command,
            "stdout": "",
            "stderr": "",
            "duration_ms": 0.0,
            "message": "",
        }
        if not run_self_test:
            probe_result["message"] = (
                "Docker daemon reachable"
                if status["docker_daemon_reachable"]
                else "Docker daemon unavailable; code skills can use local mode until Docker is running"
            )
            return probe_result

        if not status["docker_daemon_reachable"]:
            probe_result["self_test_passed"] = False
            probe_result["message"] = "Docker daemon is not reachable for container self-test"
            return probe_result

        if not status["docker_image_cached"]:
            probe_result["self_test_passed"] = False
            probe_result["message"] = (
                f"Docker image '{settings.skill_docker_image}' is not cached locally. "
                f"Run `docker pull {settings.skill_docker_image}` to enable offline container self-test."
            )
            return probe_result

        started = time.perf_counter()
        try:
            proc = subprocess.run(
                sample_command,
                timeout=min(10, settings.skill_timeout_seconds),
                capture_output=True,
                text=True,
                check=False,
            )
            probe_result["self_test_ran"] = True
            probe_result["duration_ms"] = round((time.perf_counter() - started) * 1000.0, 2)
            probe_result["stdout"] = (proc.stdout or "").strip()
            probe_result["stderr"] = (proc.stderr or "").strip()
            probe_result["self_test_passed"] = proc.returncode == 0 and '"ok": true' in probe_result["stdout"].lower()
            probe_result["message"] = (
                "Isolated Docker container self-test passed (--network none --read-only --cap-drop ALL)"
                if probe_result["self_test_passed"]
                else f"Docker self-test exited with code {proc.returncode}"
            )
        except Exception as exc:
            probe_result["self_test_ran"] = True
            probe_result["self_test_passed"] = False
            probe_result["duration_ms"] = round((time.perf_counter() - started) * 1000.0, 2)
            probe_result["stderr"] = str(exc)
            probe_result["message"] = f"Docker self-test failed: {exc}"
        return probe_result

    def build_docker_command(self, package_dir: Path, entrypoint: str, payload_json: str) -> list[str]:
        settings = get_settings()
        return [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--memory",
            str(settings.skill_memory_limit),
            "--cpus",
            str(settings.skill_cpu_limit),
            "--pids-limit",
            str(settings.skill_pids_limit),
            "-v",
            f"{package_dir.resolve()}:/skill:ro",
            "-w",
            "/skill",
            "-e",
            f"DEVSTUDIO_SKILL_INPUT={payload_json}",
            settings.skill_docker_image,
            "python",
            f"/skill/{entrypoint}",
        ]

    def execute_prompt_skill(self, skill: dict, inputs: dict, task_id: str | None = None) -> dict:
        if self.llm_provider is None:
            raise RuntimeError("Prompt skill execution requires an LLM provider")
        started = time.perf_counter()
        response = self.llm_provider.complete(
            "skill_runner",
            user_prompt=json.dumps(inputs, ensure_ascii=False),
            system_prompt=skill["prompt_instructions"],
            task_id=task_id,
        )
        return {
            "output": {
                "result": response.get("content", ""),
                "mode": "prompt",
                "trace_id": response.get("trace_id"),
            },
            "stdout": "",
            "stderr": "",
            "sandbox_mode": "prompt_only",
            "duration_ms": round((time.perf_counter() - started) * 1000.0, 2),
        }

    @staticmethod
    def _remove_timed_out_container(name: str) -> str:
        # Killing the CLI alone leaves the workload running in the daemon.
        try:
            subprocess.run(
                ["docker", "container", "rm", "--force", name],
                timeout=5, capture_output=True, text=True, check=False,
            )
            check = subprocess.run(
                ["docker", "container", "ls", "--all", "--quiet", "--filter", f"name=^/{name}$"],
                timeout=5, capture_output=True, text=True, check=True,
            )
            if not check.stdout.strip():
                return ""
        except (OSError, subprocess.SubprocessError):
            pass
        return f" Could not verify cleanup of container {name}."

    def execute_code_skill(self, skill: dict, inputs: dict, sandbox_override: str | None = None) -> dict:
        settings = get_settings()
        mode = sandbox_override or settings.skill_sandbox
        if mode not in ("local", "docker"):
            raise ValueError(f"Unsupported skill sandbox mode '{mode}'")
        package_dir = Path(skill.get("package_path") or "").expanduser().resolve()
        entrypoint = skill.get("entrypoint") or ""
        script_path = (package_dir / entrypoint).resolve()
        if not package_dir.is_dir():
            raise ValueError(f"Skill package directory does not exist: {package_dir}")
        if package_dir not in script_path.parents:
            raise ValueError("Skill entrypoint must remain inside its package directory")
        if not script_path.is_file():
            raise ValueError(f"Skill entrypoint does not exist: {script_path}")

        payload_json = json.dumps(inputs, ensure_ascii=False)
        timeout = settings.skill_timeout_seconds
        docker_command_preview = self.build_docker_command(package_dir, entrypoint, payload_json)
        started = time.perf_counter()
        if mode == "docker":
            container_name = f"devstudio-skill-{uuid.uuid4().hex}"
            command = [*docker_command_preview[:2], "--name", container_name, *docker_command_preview[2:]]
            run_kwargs: dict[str, Any] = {}
        else:
            command = [sys.executable, str(script_path)]
            environment = os.environ.copy()
            environment["DEVSTUDIO_SKILL_INPUT"] = payload_json
            run_kwargs = {"input": payload_json, "cwd": str(package_dir), "env": environment}

        try:
            process = subprocess.run(
                command,
                timeout=timeout,
                capture_output=True,
                text=True,
                check=False,
                **run_kwargs,
            )
        except subprocess.TimeoutExpired as exc:
            duration = round((time.perf_counter() - started) * 1000.0, 2)
            stdout = _as_text(exc.stdout)
            stderr = _as_text(exc.stderr)
            if mode == "docker":
                stderr += self._remove_timed_out_container(container_name)
            raise SkillSandboxError(
                f"Skill execution timed out after {timeout} seconds in {mode} sandbox. "
                f"stdout: {stdout} stderr: {stderr}",
                stdout=stdout,
                stderr=stderr,
                sandbox_mode=mode,
                duration_ms=duration,
            ) from exc
        except OSError as exc:
            duration = round((time.perf_counter() - started) * 1000.0, 2)
            raise SkillSandboxError(
                f"Unable to start {mode} skill sandbox: {exc}",
                sandbox_mode=mode,
                duration_ms=duration,
            ) from exc

        duration = round((time.perf_counter() - started) * 1000.0, 2)
        stdout = process.stdout or ""
        stderr = process.stderr or ""
        if process.returncode != 0:
            raise SkillSandboxError(
                f"Skill execution failed in {mode} sandbox (exit code {process.returncode}). "
                f"stdout: {stdout} stderr: {stderr}",
                stdout=stdout,
                stderr=stderr,
                sandbox_mode=mode,
                duration_ms=duration,
            )
        try:
            output = json.loads(stdout.strip())
        except json.JSONDecodeError as exc:
            raise SkillSandboxError(
                f"Skill returned invalid JSON in {mode} sandbox: {exc}. stdout: {stdout} stderr: {stderr}",
                stdout=stdout,
                stderr=stderr,
                sandbox_mode=mode,
                duration_ms=duration,
            ) from exc
        if not isinstance(output, dict):
            raise SkillSandboxError(
                f"Skill JSON output must be an object. stdout: {stdout} stderr: {stderr}",
                stdout=stdout,
                stderr=stderr,
                sandbox_mode=mode,
                duration_ms=duration,
            )
        return {
            "output": output,
            "stdout": stdout,
            "stderr": stderr,
            "sandbox_mode": mode,
            "docker_command_preview": docker_command_preview,
            "duration_ms": duration,
        }


def _as_text(value: str | bytes | None) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value or ""
