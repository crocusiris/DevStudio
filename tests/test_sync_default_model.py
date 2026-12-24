from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.config import reset_settings_cache
from app.persistence.db import Database
from app.providers.llm import LLMProvider
from scripts.sync_default_model import DEFAULT_MODEL, main, sync_default_model


@pytest.fixture
def model_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[pytest.MonkeyPatch]:
    monkeypatch.setenv("DEVSTUDIO_LLM_DEFAULT_MODEL", DEFAULT_MODEL)
    monkeypatch.setenv("DEVSTUDIO_LLM_FALLBACK_MODEL", DEFAULT_MODEL)
    reset_settings_cache()
    yield monkeypatch
    reset_settings_cache()


def _configs(db: Database) -> list[dict[str, object]]:
    return db.fetchall("SELECT * FROM llm_agent_configs ORDER BY agent_code")


def test_sync_defaults_dry_run_apply_and_preserve_custom_configs(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    model_env: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "existing.db"
    db = Database(db_path)
    provider = LLMProvider(db)
    provider.update_agent_config(
        "analyzer",
        primary_model=DEFAULT_MODEL,
        fallback_models=[DEFAULT_MODEL],
        temperature=0.7,
        prompt_code="analyzer_default",
    )
    provider.update_agent_config(
        "reviewer",
        primary_model=DEFAULT_MODEL,
        fallback_models=["custom-fallback", DEFAULT_MODEL],
        prompt_code="reviewer_default",
    )
    provider.update_agent_config(
        "reporter",
        primary_model="custom-primary",
        fallback_models=[DEFAULT_MODEL],
        prompt_code="reporter_default",
    )
    before = _configs(db)
    expected_agents = {
        row["agent_code"]
        for row in before
        if row["agent_code"] not in {"analyzer", "reviewer", "reporter"}
    }

    model_env.setenv("DEVSTUDIO_LLM_DEFAULT_MODEL", "kimi-k2.6")
    reset_settings_cache()
    assert main(["--db", str(db_path)]) == 0
    dry_run = json.loads(capsys.readouterr().out)
    assert dry_run["dry_run"] is True
    assert dry_run["updated"] == 0
    assert dry_run["matched"] == len(expected_agents)
    assert set(dry_run["agents"]) == expected_agents
    assert _configs(db) == before

    assert main(["--db", str(db_path), "--apply"]) == 0
    applied = json.loads(capsys.readouterr().out)
    assert applied["dry_run"] is False
    assert applied["updated"] == len(expected_agents)
    after = {row["agent_code"]: row for row in _configs(db)}
    for old_row in before:
        agent_code = str(old_row["agent_code"])
        new_row = after[agent_code]
        if agent_code not in expected_agents:
            assert new_row == old_row
            continue
        assert new_row["primary_model"] == "kimi-k2.6"
        assert new_row["fallback_models_json"] == old_row["fallback_models_json"]
        for field in old_row:
            if field not in {"primary_model", "updated_at"}:
                assert new_row[field] == old_row[field]

    unchanged = _configs(db)
    assert main(["--db", str(db_path), "--apply"]) == 0
    repeated = json.loads(capsys.readouterr().out)
    assert repeated["matched"] == 0
    assert repeated["updated"] == 0
    assert _configs(db) == unchanged


def test_sync_validates_target_and_existing_schema(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        sync_default_model(tmp_path / "missing.db", " ")

    db_path = tmp_path / "empty.db"
    sqlite3.connect(db_path).close()
    with pytest.raises(ValueError, match="has no llm_agent_configs table"):
        sync_default_model(db_path, "kimi-k2.6")

    with pytest.raises(FileNotFoundError, match="does not exist"):
        sync_default_model(tmp_path / "missing.db", "kimi-k2.6")
