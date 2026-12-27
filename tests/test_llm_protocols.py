from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api import workflows_mcp_llm_bench
from app.config import Settings
from app.main import create_app
from app.persistence.db import Database
from app.providers.llm import LLMProvider
from app.providers.llm_protocols import connection, provider_status


@pytest.fixture
def llm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> LLMProvider:
    for name in ("LLM_PROVIDER", "LLM_BASE_URL", "OPENAI_API_KEY", "OPENAI_BASE_URL",
                 "ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY", "ANTHROPIC_VERSION"):
        for prefix in ("DEVSTUDIO_", "DEV_AGENT_"):
            monkeypatch.delenv(prefix + name, raising=False)
    monkeypatch.setenv("DEVSTUDIO_LLM_API_KEY", "openai-example")
    provider = LLMProvider(Database(tmp_path / "llm.db"))
    provider.settings = Settings(_env_file=None)
    return provider


def test_provider_defaults_and_legacy_aliases(llm: LLMProvider, monkeypatch: pytest.MonkeyPatch) -> None:
    assert connection(llm.settings, "openai").endpoint == "https://api.openai.com/v1/chat/completions"
    monkeypatch.setenv("DEV_AGENT_LLM_PROVIDER", "Anthropic")
    settings = Settings(_env_file=None)
    assert settings.llm_provider == "anthropic"
    assert connection(settings, "anthropic").endpoint == "https://api.anthropic.com/v1/messages"
    assert not connection(settings, "openai").key
    monkeypatch.setenv("DEVSTUDIO_LLM_PROVIDER", "invalid")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_cross_protocol_fallback_does_not_share_credentials(llm: LLMProvider, monkeypatch: pytest.MonkeyPatch) -> None:
    llm.settings.anthropic_base_url = "https://gateway.invalid/tenant/v1/"
    llm.settings.anthropic_api_key = "anthropic-example"
    llm.settings.anthropic_version = "2026-10-21"
    calls = []

    def post(client, url, headers, json):
        calls.append((url, headers, json))
        if len(calls) == 1:
            return httpx.Response(429, request=httpx.Request("POST", url))
        return httpx.Response(200, request=httpx.Request("POST", url), json={"content": [
            {"type": "thinking", "thinking": "skip"}, {"type": "text", "text": "First"},
            {"type": "tool_use"}, {"type": "text", "text": "Second"},
        ]})

    monkeypatch.setattr(httpx.Client, "post", post)
    llm.update_agent_config("planner", "openai:gpt-4o-mini", ["anthropic:custom:model"], max_tokens=512)
    result = llm.complete("planner", "Request", system_prompt="Plan")
    assert result["model"] == "anthropic:custom:model" and result["fallback_used"]
    assert result["content"] == "First\nSecond"
    assert calls[0][1]["Authorization"] == "Bearer openai-example"
    assert "x-api-key" not in calls[0][1]
    assert calls[0][2]["model"] == "gpt-4o-mini"
    assert calls[1] == ("https://gateway.invalid/tenant/v1/messages", {
        "Content-Type": "application/json", "x-api-key": "anthropic-example", "anthropic-version": "2026-10-21",
    }, {"model": "custom:model", "system": "Plan", "messages": [{"role": "user", "content": "Request"}],
        "max_tokens": 512})
    assert llm.list_traces()[0]["error"] == "openai: HTTP 429"


@pytest.mark.parametrize("response", [{"content": []}, {"content": [{"type": "tool_use"}]}, {"error": "bad"}])
def test_empty_anthropic_output_recovers_locally(llm: LLMProvider, monkeypatch: pytest.MonkeyPatch, response) -> None:
    llm.settings.llm_provider = "anthropic"
    llm.settings.llm_base_url = "https://gateway.invalid/v1/messages/"

    def post(client, url, headers, json):
        assert url == "https://gateway.invalid/v1/messages"
        assert headers["anthropic-version"] == "2023-06-01"
        assert "thinking" not in json
        return httpx.Response(200, request=httpx.Request("POST", url), json=response)

    monkeypatch.setattr(httpx.Client, "post", post)
    result = llm.complete("planner", "Request", force_model="kimi-k2.6")
    assert result["fallback_used"] and result["model"] == "local-heuristic-v1"
    assert "no usable text" in llm.list_traces()[0]["error"]


def test_custom_url_does_not_inherit_other_connections_key(llm: LLMProvider) -> None:
    llm.settings.openai_base_url = "https://third-party.invalid"
    assert not connection(llm.settings, "openai").key
    assert not provider_status(llm.settings)["providers"]["anthropic"]["key_configured"]
    with pytest.raises(RuntimeError, match="missing API key"):
        llm.test_model("anthropic:test")


def test_http_probe_no_fallback_or_secret_exposure(llm: LLMProvider, monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    llm.settings.llm_base_url = "https://user:pass@gateway.invalid/token-in-path"
    monkeypatch.setattr(workflows_mcp_llm_bench, "get_container", lambda: SimpleNamespace(llm=llm, settings=llm.settings))
    client = TestClient(create_app())
    info = client.get("/api/llm/providers")
    assert info.json()["providers"]["openai"] == {"host": "gateway.invalid", "key_configured": True}
    assert "pass" not in info.text and "token-in-path" not in info.text and "openai-example" not in info.text
    assert client.post("/api/llm/test", json={"model": " "}).status_code == 422
    response = client.post("/api/llm/test", json={"model": "local-heuristic-v1"})
    assert response.status_code == 200
    assert response.json()["model"] == "local-heuristic-v1"

    def reject(self, request, **kwargs):
        return httpx.Response(401, request=request, text="openai-example")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reject)
    response = client.post("/api/llm/test", json={"model": "openai:demo"})
    assert response.status_code == 502 and response.json()["detail"] == "openai: HTTP 401"
    assert not llm.list_traces()


def test_openai_reasoning_route_and_block_response(llm: LLMProvider, monkeypatch: pytest.MonkeyPatch) -> None:
    llm.settings.openai_base_url = "https://gateway.invalid/chat/completions/"
    llm.settings.openai_api_key = "openai-test"
    requests = []

    def post(client, url, headers, json):
        requests.append((url, json))
        blocks = [{"type": "text", "text": "Plan"}, {"type": "text", "text": "Complete"}]
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"choices": [{"message": {"content": blocks}}]})

    monkeypatch.setattr(httpx.Client, "post", post)
    result = llm.complete("planner", "Question", system_prompt="Plan", force_model="openai:o3-mini")
    assert result["content"] == "Plan\nComplete"
    assert requests == [("https://gateway.invalid/chat/completions", {
        "model": "o3-mini", "max_completion_tokens": 2048,
        "messages": [{"role": "developer", "content": "Plan"}, {"role": "user", "content": "Question"}],
    })]


def test_ab_variant_uses_anthropic_on_openai_default(llm: LLMProvider, monkeypatch: pytest.MonkeyPatch) -> None:
    llm.settings.anthropic_api_key = "anthropic-test"
    llm.settings.anthropic_base_url = "https://anthropic.invalid"
    llm.update_agent_config("reviewer", "openai:main", ab_enabled=True,
                            ab_variant_model="anthropic:variant", ab_traffic_ratio=1.0)
    requests = []

    def post(client, url, headers, json):
        requests.append((url, headers["x-api-key"], json["model"]))
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"content": [{"type": "text", "text": "Reviewed"}]})

    monkeypatch.setattr(httpx.Client, "post", post)
    result = llm.complete("reviewer", "Review", ab_seed="fixed")
    assert result["ab_variant"] == "B" and not result["fallback_used"]
    assert requests == [("https://anthropic.invalid/v1/messages", "anthropic-test", "variant")]
    assert llm.list_traces()[0]["model"] == "anthropic:variant"
