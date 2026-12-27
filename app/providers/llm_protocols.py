"""Wire formats for non-streaming text completions. Credentials stay server-side."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.config import Settings

BASE_URLS = {"openai": "https://api.openai.com/v1", "anthropic": "https://api.anthropic.com/v1"}


def split_route(model: str, default: str) -> tuple[str, str]:
    prefix, separator, name = model.partition(":")
    if separator and prefix in BASE_URLS:
        return prefix, name
    return default, model


@dataclass(frozen=True)
class Connection:
    protocol: str
    base_url: str
    key: str = field(repr=False)

    @property
    def endpoint(self) -> str:
        suffix = "/messages" if self.protocol == "anthropic" else "/chat/completions"
        base = self.base_url.rstrip("/")
        if not urlsplit(base).path:
            base += "/v1"
        return base if base.endswith(suffix) else base + suffix


def connection(settings: Settings, protocol: str) -> Connection:
    if protocol == "anthropic":
        url, key = settings.anthropic_base_url, settings.anthropic_api_key
    else:
        url, key = settings.openai_base_url, settings.openai_api_key
    # Never send the legacy connection's key to a different configured host.
    if protocol == settings.llm_provider and not (url or key):
        url, key = settings.llm_base_url, settings.llm_api_key
    return Connection(protocol, url.strip() or BASE_URLS[protocol], key.strip())


def provider_status(settings: Settings) -> dict[str, Any]:
    providers = {}
    for protocol in BASE_URLS:
        config = connection(settings, protocol)
        try:
            host = urlsplit(config.base_url).hostname
        except ValueError:
            host = None
        providers[protocol] = {"host": host, "key_configured": bool(config.key)}
    return {
        "default_provider": settings.llm_provider,
        "default_model": settings.llm_default_model,
        "providers": providers,
    }


def _text(protocol: str, data: dict[str, Any]) -> str:
    try:
        content = data["content"] if protocol == "anthropic" else data["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = "\n".join(
                block["text"] for block in content
                if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str)
            )
        if isinstance(content, str) and content.strip():
            return content
    except (KeyError, IndexError, TypeError):
        pass
    raise RuntimeError(f"{protocol}: no usable text in model response")


def invoke_remote(
    settings: Settings, route: str, system: str, user: str, temperature: float, max_tokens: int,
) -> str:
    protocol, model = split_route(route, settings.llm_provider)
    config = connection(settings, protocol)
    if not config.key:
        raise RuntimeError(f"{protocol}: missing API key (DEVSTUDIO_{protocol.upper()}_API_KEY)")
    if not model.strip():
        raise RuntimeError(f"{protocol}: missing model ID")

    headers = {"Content-Type": "application/json"}
    messages = [{"role": "user", "content": user}]
    payload: dict[str, Any] = {"model": model, "messages": messages}
    if protocol == "anthropic":
        headers.update({"x-api-key": config.key, "anthropic-version": settings.anthropic_version})
        # Current Messages versions and some models reject sampling parameters.
        payload.update(system=system, max_tokens=max_tokens)
    else:
        headers["Authorization"] = f"Bearer {config.key}"
        reasoning = model.startswith(("o1", "o3", "o4", "gpt-5", "gpt-6"))
        messages.insert(0, {"role": "developer" if reasoning else "system", "content": system})
        if reasoning:
            payload["max_completion_tokens"] = max_tokens
        else:
            payload.update(max_tokens=max_tokens, temperature=temperature)
        if model == "kimi-k2.6":
            payload.update(temperature=0.6, thinking={"type": "disabled"})

    # Traces are readable in the UI. Never persist raw HTTP errors, headers or URLs.
    try:
        with httpx.Client(timeout=settings.llm_timeout_seconds) as client:
            response = client.post(config.endpoint, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()
    except httpx.HTTPStatusError as exc:
        raise RuntimeError(f"{protocol}: HTTP {exc.response.status_code}") from None
    except httpx.TimeoutException:
        raise RuntimeError(f"{protocol}: request timed out") from None
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as exc:
        raise RuntimeError(f"{protocol}: {type(exc).__name__}") from None
    return _text(protocol, data)
