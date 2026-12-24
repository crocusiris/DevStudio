from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest

from app.persistence.db import Database
from app.providers.llm import LLMProvider


@pytest.fixture
def mock_requests(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    class MockResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {"choices": [{"message": {"content": "mock completion"}}]}

    class MockClient:
        def __init__(self, timeout: float) -> None:
            self.timeout = timeout

        def __enter__(self) -> MockClient:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def post(self, url: str, headers: dict[str, str], json: dict[str, Any]) -> MockResponse:
            calls.append({"url": url, "json": json, "timeout": self.timeout})
            return MockResponse()

    monkeypatch.setattr(httpx, "Client", MockClient)
    return calls


def _provider(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> LLMProvider:
    provider = LLMProvider(Database(tmp_path / "moonshot.db"))
    monkeypatch.setattr(provider.settings, "llm_api_key", "mock-only")
    monkeypatch.setattr(provider.settings, "llm_base_url", "https://configured.invalid/v1/")
    return provider


def test_kimi_k26_uses_moonshot_instant_request(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mock_requests: list[dict[str, Any]],
) -> None:
    provider = _provider(tmp_path, monkeypatch)

    content = provider._invoke_model(
        model="kimi-k2.6",
        agent_code="planner",
        system_prompt="Plan the change",
        user_prompt="Add instant mode",
        temperature=0.2,
        max_tokens=1024,
    )

    assert content == "mock completion"
    assert mock_requests == [
        {
            "url": "https://configured.invalid/v1/chat/completions",
            "timeout": provider.settings.llm_timeout_seconds,
            "json": {
                "model": "kimi-k2.6",
                "temperature": 0.6,
                "max_tokens": 1024,
                "messages": [
                    {"role": "system", "content": "Plan the change"},
                    {"role": "user", "content": "Add instant mode"},
                ],
                "thinking": {"type": "disabled"},
            },
        }
    ]


def test_other_models_keep_configured_request(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mock_requests: list[dict[str, Any]],
) -> None:
    provider = _provider(tmp_path, monkeypatch)

    provider._invoke_model(
        model="gpt-4o-mini",
        agent_code="planner",
        system_prompt="Plan the change",
        user_prompt="Keep existing behavior",
        temperature=0.2,
        max_tokens=512,
    )

    request = mock_requests[0]
    assert request["url"] == "https://configured.invalid/v1/chat/completions"
    assert request["json"] == {
        "model": "gpt-4o-mini",
        "temperature": 0.2,
        "max_tokens": 512,
        "messages": [
            {"role": "system", "content": "Plan the change"},
            {"role": "user", "content": "Keep existing behavior"},
        ],
    }
