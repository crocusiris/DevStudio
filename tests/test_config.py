from __future__ import annotations

from pathlib import Path

import pytest

from app.config import Settings


def test_environment_prefers_devstudio_and_falls_back_to_legacy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVSTUDIO_HOST", "new-host")
    monkeypatch.setenv("DEV_AGENT_HOST", "legacy-host")
    monkeypatch.setenv("DEV_AGENT_PORT", "9001")

    settings = Settings(_env_file=None)

    assert settings.host == "new-host"
    assert settings.port == 9001


def test_dotenv_prefers_devstudio_and_falls_back_to_legacy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("DEVSTUDIO_HOST", "DEV_AGENT_HOST", "DEVSTUDIO_PORT", "DEV_AGENT_PORT"):
        monkeypatch.delenv(name, raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "DEVSTUDIO_HOST=new-host\nDEV_AGENT_HOST=legacy-host\nDEV_AGENT_PORT=9001\n",
        encoding="utf-8",
    )

    settings = Settings(_env_file=env_file)

    assert settings.host == "new-host"
    assert settings.port == 9001
