from __future__ import annotations

import json
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.container import reset_container
from app.config import reset_settings_cache
from app.main import create_app
from app.persistence.db import Database
from scripts.plugin_cli import main


ROOT = Path(__file__).resolve().parent.parent


def test_code_skill_plugin_cli_full_publish_lifecycle(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    package = tmp_path / "contract_skill"
    archive = tmp_path / "dist" / "contract-skill.zip"
    assert main(["init", str(package), "--code", "contract_skill", "--author", "Integration Test"]) == 0
    assert (package / "plugin.json").is_file()
    assert (package / "run.py").is_file()
    capsys.readouterr()

    assert main(["validate", str(package)]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["valid"] is True
    assert preview["signature_verified"] is True

    assert main(["test", str(package)]) == 0
    test_summary = json.loads(capsys.readouterr().out)
    assert test_summary["package_code"] == "contract_skill"
    assert test_summary["test_runs"][0]["passed"] is True
    assert test_summary["test_runs"][0]["failed_cases"] == 0

    assert main(["verify", str(package)]) == 0
    capsys.readouterr()

    manifest_path = package / "plugin.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["description"] = "Tampered after signing"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    assert main(["verify", str(package)]) == 2
    assert "FAILED" in capsys.readouterr().err

    assert main(["sign", str(package)]) == 0
    capsys.readouterr()
    assert main(["verify", str(package)]) == 0
    capsys.readouterr()

    assert main(["pack", str(package), "--out", str(archive)]) == 0
    packed = json.loads(capsys.readouterr().out)
    assert packed["archive"] == str(archive)
    assert archive.is_file()
    with zipfile.ZipFile(archive) as zipped:
        assert {"plugin.json", "run.py"} <= set(zipped.namelist())
        assert json.loads(zipped.read("plugin.json"))["description"] == "Tampered after signing"
        assert b"DEVSTUDIO_SKILL_INPUT" in zipped.read("run.py")


def test_prompt_skill_scaffold_validates_as_prompt_only(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    package = tmp_path / "prompt_skill"
    assert main(["init", str(package), "--code", "prompt_skill", "--execution", "prompt"]) == 0
    capsys.readouterr()
    skill_path = package / "SKILL.md"
    assert skill_path.is_file()
    assert not (package / "plugin.json").exists()
    assert not (package / "run.py").exists()

    assert main(["validate", str(skill_path)]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["valid"] is True
    assert preview["manifest"]["pack_type"] == "skill_pack"
    assert preview["manifest"]["skills"][0]["execution_type"] == "prompt"
    assert preview["manifest"]["skills"][0]["entrypoint"] == ""


@pytest.mark.parametrize(
    "package_path",
    [
        ROOT / "docs" / "plugin_publishing_example",
        ROOT / "docs" / "plugin_publishing_example" / "external_adr_reviewer" / "SKILL.md",
    ],
)
def test_publishing_examples_validate_cleanly(
    package_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["validate", str(package_path)]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["valid"] is True
    assert preview["errors"] == []
    if package_path.is_dir():
        assert preview["signature_verified"] is True
    else:
        assert preview["manifest"]["skills"][0]["execution_type"] == "prompt"


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("DEVSTUDIO_LLM_API_KEY", "")
    monkeypatch.setenv("DEVSTUDIO_EMBEDDING_API_KEY", "")
    monkeypatch.setenv("DEVSTUDIO_PGVECTOR_DSN", "")
    monkeypatch.setenv("DEVSTUDIO_RAG_RERANKER", "none")
    monkeypatch.setenv("DEVSTUDIO_SKILL_SANDBOX", "local")
    reset_settings_cache()
    reset_container(db=Database(tmp_path / "sandbox.db"))
    yield TestClient(create_app())
    reset_settings_cache()


def test_sandbox_status_probe_and_local_override_api(client: TestClient) -> None:
    status_response = client.get("/api/skills/sandbox-status")
    assert status_response.status_code == 200
    status = status_response.json()
    assert isinstance(status["docker_version"], str)
    assert isinstance(status["docker_image_cached"], bool)
    assert status["security_constraints"]["network"] == "none"
    assert status["security_constraints"]["read_only_root"] is True
    assert status["security_constraints"]["cap_drop"] == ["ALL"]
    assert status["security_constraints"]["no_new_privileges"] is True

    probe_response = client.post("/api/skills/sandbox-probe", json={"run_self_test": False})
    assert probe_response.status_code == 200
    probe = probe_response.json()
    assert probe["self_test_requested"] is False
    assert probe["self_test_ran"] is False
    command = probe["command_preview"]
    assert command[command.index("--network") + 1] == "none"
    assert "--read-only" in command
    assert command[command.index("--cap-drop") + 1] == "ALL"
    assert command[command.index("--security-opt") + 1] == "no-new-privileges"

    approval = client.post(
        "/api/skills/code_complexity_audit/approvals",
        json={"agent_code": "skill_console", "status": "approved", "approved_by": "integration-admin"},
    )
    assert approval.status_code == 200
    invocation_response = client.post(
        "/api/skills/code_complexity_audit/invoke",
        json={
            "agent_code": "skill_console",
            "inputs": {"code": "def add(a, b):\n    return a + b\n"},
            "sandbox_override": "local",
        },
    )
    assert invocation_response.status_code == 200, invocation_response.text
    invocation = invocation_response.json()
    assert invocation["status"] == "success"
    assert invocation["sandbox_mode"] == "local"
    assert invocation["output"]["function_count"] == 1
    preview = invocation["docker_command_preview"]
    assert preview
    assert preview[preview.index("--network") + 1] == "none"
    assert "--read-only" in preview
    assert preview[preview.index("--cap-drop") + 1] == "ALL"
    assert preview[preview.index("--security-opt") + 1] == "no-new-privileges"
