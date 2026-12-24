"""OpenAI-compatible chat adapter (Fireworks) with the same surface as ``OllamaAdapter``.

The API key is read from a file on each call and only ever leaves in the
Authorization header. Provider, base URL and key file are deploy-time
settings: the settings API has no login, so it must not be able to repoint them.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import httpx

from app.services.ai_ollama_adapter import OllamaAdapter, OllamaError

logger = logging.getLogger(__name__)

_DEFAULT_MAX_TOKENS = 2000
_REMOTE_TIMEOUT_CAP_S = 60


class OpenAIAdapter:
    def __init__(self, base_url: str, api_key_file: str, timeout_s: int = 60) -> None:
        self.url = (base_url or "").rstrip("/")
        self.api_key_file = api_key_file
        self.timeout_s = timeout_s

    def _headers(self) -> dict[str, str]:
        try:
            key = Path(self.api_key_file).read_text().strip()
        except OSError as exc:
            raise OllamaError(f"AI API key file is not readable: {exc.strerror}") from exc
        if not key:
            raise OllamaError("AI API key file is empty")
        return {"Authorization": f"Bearer {key}"}

    async def list_models(self) -> list[str]:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                r = await client.get(f"{self.url}/models", headers=self._headers())
                r.raise_for_status()
                return [m["id"] for m in r.json().get("data", []) if m.get("id")]
        except Exception as exc:  # noqa: BLE001
            logger.warning("AI list_models failed: %s", exc)
            return []

    async def has_model(self, name: str) -> bool:
        return name in await self.list_models()

    # A hosted API has no memory to manage.
    async def unload_model(self, name: str) -> None:
        return None

    async def loaded_models(self) -> list[dict[str, Any]]:
        return []

    async def free_vram_for(self, needed_models: set[str]) -> list[str]:
        return []

    async def generate_json(
        self,
        model: str,
        prompt: str,
        system: str | None = None,
        images_b64: list[str] | None = None,
        temperature: float = 0.2,
        num_ctx: int | None = None,
        num_predict: int | None = None,
        repeat_penalty: float | None = None,
    ) -> dict[str, Any]:
        if images_b64:
            raise OllamaError("Vision is not supported with a hosted AI provider")
        messages = [{"role": "system", "content": system}] if system else []
        messages.append({"role": "user", "content": prompt})
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": num_predict or _DEFAULT_MAX_TOKENS,
            "response_format": {"type": "json_object"},
            # Reasoning models otherwise spend the whole token budget thinking.
            "reasoning_effort": "none",
        }
        headers = self._headers()
        try:
            async with httpx.AsyncClient(timeout=self.timeout_s) as client:
                url = f"{self.url}/chat/completions"
                r = await client.post(url, json=payload, headers=headers)
                if r.status_code == 400 and "reasoning_effort" in r.text:
                    del payload["reasoning_effort"]
                    r = await client.post(url, json=payload, headers=headers)
                r.raise_for_status()
                raw = r.json()["choices"][0]["message"].get("content")
        except httpx.HTTPStatusError as exc:
            raise OllamaError(
                f"AI HTTP {exc.response.status_code}: {exc.response.text[:200]}"
            ) from exc
        except Exception as exc:  # noqa: BLE001
            raise OllamaError(f"AI request failed: {type(exc).__name__}") from exc

        if not raw:
            raise OllamaError("AI returned an empty response")
        try:
            out = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise OllamaError(f"AI response was not valid JSON: {raw[:200]!r}") from exc
        if not isinstance(out, dict):
            raise OllamaError("AI response was not a JSON object")
        return out


def build_llm_adapter(config, timeout_s: int | None = None, ollama_url: str | None = None):
    """The adapter for the configured provider. ``ollama_url`` only affects Ollama."""
    timeout = timeout_s or config.ai_ollama_timeout_s
    if config.ai_provider == "openai":
        return OpenAIAdapter(
            config.ai_base_url, config.ai_api_key_file, min(timeout, _REMOTE_TIMEOUT_CAP_S)
        )
    return OllamaAdapter(ollama_url or config.ai_ollama_url, timeout_s=timeout)
