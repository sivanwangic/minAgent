"""OpenAI-compatible LLM API client layer."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Callable, Protocol


class LLMClient(Protocol):
    """Protocol for chat completion providers."""

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        model: str,
    ) -> dict[str, Any]:
        """Return a single assistant message dict (OpenAI message format)."""
        ...


class OpenAICompatibleClient:
    """Minimal stdlib HTTP client for OpenAI-compatible /chat/completions endpoints."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        timeout: int = 90,
        temperature: float | None = None,
        max_tokens: int | None = None,
        transport: Callable[[urllib.request.Request, int], bytes] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.temperature = temperature
        self.max_tokens = max_tokens
        self._transport = transport or self._default_transport

    @staticmethod
    def _default_transport(req: urllib.request.Request, timeout: int) -> bytes:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()

    def build_payload(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        model: str,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
        }
        if tools:
            payload["tools"] = tools
        if self.temperature is not None:
            payload["temperature"] = self.temperature
        if self.max_tokens is not None:
            payload["max_tokens"] = self.max_tokens
        return payload

    def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        model: str,
    ) -> dict[str, Any]:
        endpoint = f"{self.base_url}/chat/completions"
        payload = self.build_payload(messages, tools, model)
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            raw = self._transport(req, self.timeout)
            data = json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as err:
            body = err.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"API HTTP {err.code}: {body}") from err
        except urllib.error.URLError as err:
            raise RuntimeError(f"API connection error: {err.reason}") from err

        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError(f"Unexpected API response (no choices): {data}")
        return choices[0]["message"]
