"""External & On-Premise Local LLM Gateway (Ollama & OpenAI-Compatible APIs).

Zero external dependencies: uses Python standard library urllib.request.
Falls back cleanly to offline deterministic mode whenever provider == 'builtin'
or if the configured endpoint is unreachable.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from backend.i18n import tr
from backend.models import LlmConfig

logger = logging.getLogger(__name__)

MAX_LLM_RESPONSE_BYTES = 8 * 1024 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow redirects: urllib would re-send the Authorization (API key) header to
    whatever host the endpoint redirects to, and could be bounced to another scheme."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        raise urllib.error.HTTPError(req.full_url, code, f"Redirect to {newurl!r} refused", headers, fp)


_OPENER = urllib.request.build_opener(_NoRedirect)


def llm_base_url_error(base_url: str) -> str | None:
    """Return a localized error if ``base_url`` is not an absolute http(s) URL, else None."""
    try:
        parts = urllib.parse.urlsplit(base_url.strip())
        host = parts.hostname
    except ValueError:
        host = None
        parts = None
    if parts is None or parts.scheme.lower() not in ("http", "https") or not host:
        return tr(
            "LLM 엔드포인트 URL은 http:// 또는 https://로 시작하는 절대 주소여야 합니다.",
            "The LLM endpoint URL must be an absolute http:// or https:// URL.",
        )
    if parts.username or parts.password:
        return tr(
            "LLM 엔드포인트 URL에 사용자 이름/비밀번호를 넣지 마세요. API 키 필드를 사용하세요.",
            "Do not put credentials in the LLM endpoint URL; use the API key field.",
        )
    return None


def _read_json(resp: Any) -> dict[str, Any]:
    raw = resp.read(MAX_LLM_RESPONSE_BYTES + 1)
    if len(raw) > MAX_LLM_RESPONSE_BYTES:
        raise ValueError("LLM response too large")
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("LLM response is not a JSON object")
    return data


def _open(req: urllib.request.Request, timeout: float) -> Any:
    err = llm_base_url_error(req.full_url)
    if err:
        raise ValueError(err)
    return _OPENER.open(req, timeout=timeout)


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: int) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with _open(req, timeout) as resp:
        return _read_json(resp)


def _get_json(url: str, timeout: float) -> dict[str, Any]:
    req = urllib.request.Request(url, method="GET")
    with _open(req, timeout) as resp:
        return _read_json(resp)


def _safe_error(exc: Exception, cfg: LlmConfig) -> str:
    """Exception text without the API key (some servers echo request headers back)."""
    text = f"{exc.__class__.__name__}: {exc}"
    if cfg.api_key:
        text = text.replace(cfg.api_key, "***")
    return text[:300]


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
    """Verify reachability of configured Ollama or OpenAI-compatible LLM server."""
    if cfg.provider == "builtin":
        return {
            "ok": True,
            "provider": "builtin",
            "message": tr(
                "오프라인 내장 엔진(결정론적 파서 + SSOT 규칙 생성기)이 활성화되어 있습니다.",
                "The offline built-in engine (deterministic parser + SSOT rule generator) is active.",
            ),
        }

    url_err = llm_base_url_error(cfg.base_url)
    if url_err:
        return {"ok": False, "provider": cfg.provider, "message": url_err}

    base = cfg.base_url.strip().rstrip("/")
    try:
        if cfg.provider == "ollama":
            data = _get_json(f"{base}/api/tags", timeout=min(cfg.timeout_sec, 8))
            models = [str(m.get("name", "")) for m in data.get("models", []) if isinstance(m, dict)]
            return {
                "ok": True,
                "provider": "ollama",
                "message": tr(
                    f"Ollama 연결 성공 ({len(models)}개 모델 감지)",
                    f"Connected to Ollama ({len(models)} models found)",
                ),
                "available_models": models[:10],
            }

        # OpenAI-compatible (OpenAI, vLLM, LiteLLM, LM Studio)
        headers = {"Content-Type": "application/json"}
        if cfg.api_key:
            headers["Authorization"] = f"Bearer {cfg.api_key}"
        data = _post_json(
            f"{base}/chat/completions",
            {
                "model": cfg.model,
                "messages": [{"role": "user", "content": "Reply with OK"}],
                "max_tokens": 8,
                "temperature": 0.0,
            },
            headers,
            timeout=min(cfg.timeout_sec, 12),
        )
        reply = data.get("choices", [{}])[0].get("message", {}).get("content", "")
        return {
            "ok": True,
            "provider": "openai_compat",
            "message": tr(
                f"LLM 엔드포인트 연결 성공 (모델: {cfg.model}, 응답: {reply.strip()[:24]})",
                f"Connected to LLM endpoint (model: {cfg.model}, reply: {reply.strip()[:24]})",
            ),
        }
    except Exception as exc:
        err = _safe_error(exc, cfg)
        return {
            "ok": False,
            "provider": cfg.provider,
            "message": tr(
                f"연결 실패 ({err}). 오프라인 내장 엔진으로 자동 폴백됩니다.",
                f"Connection failed ({err}). Falling back to the offline built-in engine.",
            ),
        }


def call_llm_json(cfg: LlmConfig, system_prompt: str, user_prompt: str) -> tuple[dict[str, Any] | None, str]:
    """Call configured external/local LLM expecting JSON output. Returns (json_dict_or_None, engine_label)."""
    if cfg.provider == "builtin":
        return None, "Offline Built-in Engine"
    if llm_base_url_error(cfg.base_url):
        return None, f"Offline Fallback ({cfg.provider} endpoint URL invalid)"

    base = cfg.base_url.strip().rstrip("/")
    try:
        if cfg.provider == "ollama":
            data = _post_json(
                f"{base}/api/chat",
                {
                    "model": cfg.model,
                    "stream": False,
                    "format": "json",
                    "options": {"temperature": cfg.temperature},
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
                {"Content-Type": "application/json"},
                timeout=cfg.timeout_sec,
            )
            content = data.get("message", {}).get("content", "")
            return _extract_json_block(content), f"Ollama ({cfg.model})"

        # OpenAI-compatible
        headers = {"Content-Type": "application/json"}
        if cfg.api_key:
            headers["Authorization"] = f"Bearer {cfg.api_key}"
        data = _post_json(
            f"{base}/chat/completions",
            {
                "model": cfg.model,
                "temperature": cfg.temperature,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            },
            headers,
            timeout=cfg.timeout_sec,
        )
        content = data.get("choices", [{}])[0].get("message", {}).get("content", "")
        return _extract_json_block(content), f"LLM ({cfg.model})"
    except Exception as exc:
        logger.warning("LLM call failed, using offline fallback: %s", _safe_error(exc, cfg))
        return None, f"Offline Fallback ({cfg.provider} unreachable)"
