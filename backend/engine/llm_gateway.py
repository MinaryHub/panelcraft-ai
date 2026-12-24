"""External & On-Premise Local LLM Gateway (Ollama & OpenAI-Compatible APIs).

Zero external dependencies: uses Python standard library urllib.request.
Falls back cleanly to offline deterministic mode whenever provider == 'builtin'
or if the configured endpoint is unreachable.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import re
import socket
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlsplit

from backend.config import MIB, allow_private_llm_hosts
from backend.models import LlmConfig

logger = logging.getLogger("panelcraft.llm")

MAX_RESPONSE_BYTES = 4 * MIB


class LlmError(Exception):
    """The language model could not be used. The message is safe to show to the user."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect could lead to an address that was not checked, and would receive the API key."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def check_llm_address(base_url: str) -> None:
    """Refuse addresses that would turn this server into a probe of its own network."""
    parts = urlsplit(base_url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise LlmError("The server address must start with http:// or https://.")
    try:
        resolved = socket.getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as exc:
        raise LlmError(f"The host name '{parts.hostname}' could not be resolved.") from exc
    for info in resolved:
        address = ipaddress.ip_address(str(info[4][0]).split("%")[0])
        address = getattr(address, "ipv4_mapped", None) or address
        if address.is_link_local:
            raise LlmError("Link-local addresses are not allowed.")
        if not address.is_global and not allow_private_llm_hosts():
            raise LlmError(
                "This server does not allow private network addresses. "
                "An operator can enable them with PANELCRAFT_LLM_ALLOW_PRIVATE_HOSTS=true."
            )


def _request_json(url: str, payload: dict[str, Any] | None, headers: dict[str, str], timeout: int) -> dict[str, Any]:
    check_llm_address(url)
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="GET" if payload is None else "POST")  # noqa: S310
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise LlmError("The response was too large.")
        data = json.loads(raw)
    except urllib.error.HTTPError as exc:
        raise LlmError(f"The server answered with HTTP {exc.code}.") from exc
    except (OSError, ValueError) as exc:
        reason = getattr(exc, "reason", None) or exc.__class__.__name__
        raise LlmError(f"No usable answer from the server ({reason}).") from exc
    if not isinstance(data, dict):
        raise LlmError("The answer did not have the expected format.")
    return data


def _chat_reply(data: dict[str, Any]) -> str:
    """Text of the first choice of an OpenAI-compatible answer."""
    try:
        return str(data["choices"][0]["message"]["content"] or "")
    except (KeyError, IndexError, TypeError) as exc:
        raise LlmError("The answer did not have the expected format.") from exc


def _extract_json_block(text: str) -> dict[str, Any]:
    """Extract first JSON object from LLM text response (handling markdown fences)."""
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def test_llm_connection(cfg: LlmConfig) -> dict[str, Any]:
    """Verify reachability of the configured Ollama or OpenAI-compatible server."""
    if cfg.provider == "builtin":
        return {
            "ok": True,
            "provider": "builtin",
            "message": "The built-in offline engine is active (deterministic parser and rule-based generator).",
        }
    base = cfg.base_url.rstrip("/")
    try:
        if cfg.provider == "ollama":
            data = _request_json(f"{base}/api/tags", None, {}, timeout=min(cfg.timeout_sec, 8))
            models = [str(m.get("name", "")) for m in data.get("models", []) if isinstance(m, dict)]
            return {
                "ok": True,
                "provider": "ollama",
                "message": f"Connected to Ollama ({len(models)} models).",
                "available_models": models[:10],
            }
        _chat_reply(
            _request_json(
                f"{base}/chat/completions",
                {
                    "model": cfg.model,
                    "messages": [{"role": "user", "content": "Reply with OK"}],
                    "max_tokens": 8,
                },
                _headers(cfg),
                timeout=min(cfg.timeout_sec, 12),
            )
        )
        return {"ok": True, "provider": "openai_compat", "message": f"Connected (model: {cfg.model})."}
    except LlmError as exc:
        return {
            "ok": False,
            "provider": cfg.provider,
            "message": f"Connection failed: {exc} The built-in offline engine will be used instead.",
        }


def _headers(cfg: LlmConfig) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if cfg.api_key:
        headers["Authorization"] = f"Bearer {cfg.api_key}"
    return headers


def call_llm_json(cfg: LlmConfig, system_prompt: str, user_prompt: str) -> tuple[dict[str, Any] | None, str]:
    """Ask the configured model for a JSON object. Returns (json_dict_or_None, engine_label)."""
    if cfg.provider == "builtin":
        return None, "Offline Built-in Engine"

    base = cfg.base_url.rstrip("/")
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    try:
        if cfg.provider == "ollama":
            data = _request_json(
                f"{base}/api/chat",
                {
                    "model": cfg.model,
                    "stream": False,
                    "format": "json",
                    "options": {"temperature": cfg.temperature},
                    "messages": messages,
                },
                _headers(cfg),
                timeout=cfg.timeout_sec,
            )
            content = str((data.get("message") or {}).get("content") or "")
            label = f"Ollama ({cfg.model})"
        else:
            data = _request_json(
                f"{base}/chat/completions",
                {"model": cfg.model, "temperature": cfg.temperature, "messages": messages},
                _headers(cfg),
                timeout=cfg.timeout_sec,
            )
            content = _chat_reply(data)
            label = f"LLM ({cfg.model})"
        parsed = _extract_json_block(content)
        if not isinstance(parsed, dict):
            raise LlmError("The model did not return a JSON object.")
        return parsed, label
    except (LlmError, ValueError) as exc:
        logger.warning("LLM call failed, using the offline engine: %s", exc)
        return None, f"Offline fallback ({cfg.provider} did not return a usable answer)"
