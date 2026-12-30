"""Unified LLM client with retry/backoff and Gemini -> Groq -> OpenRouter fallback chain."""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any

import requests
from dotenv import load_dotenv

from outreach.core.logger_util import get_logger

load_dotenv()
logger = get_logger(__name__)

DEFAULT_CHAIN: list[str] = ["gemini", "groq", "openrouter"]
DEFAULT_TIMEOUT_S: int = 45


def _strip_json_fences(raw_text: str) -> str:
    """Extract JSON payload cleanly if wrapped in markdown code fences."""
    text = (raw_text or "").strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text, re.IGNORECASE)
    if fence_match:
        return fence_match.group(1).strip()
    # Attempt to slice from first '{' to last '}' if prose surrounds JSON
    first_brace = text.find("{")
    last_brace = text.rfind("}")
    if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
        return text[first_brace : last_brace + 1].strip()
    return text


def _call_gemini(prompt: str, json_mode: bool = False, timeout_s: int = DEFAULT_TIMEOUT_S) -> str:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key.startswith("your_"):
        raise RuntimeError("GEMINI_API_KEY is not configured")

    model = os.getenv("GEMINI_MODEL", "gemini-2.0-flash").strip()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    params = {"key": api_key}
    body: dict[str, Any] = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.35},
    }
    if json_mode:
        body["generationConfig"]["responseMimeType"] = "application/json"

    resp = requests.post(url, params=params, json=body, timeout=timeout_s)
    resp.raise_for_status()
    data = resp.json()
    candidates = data.get("candidates") or []
    if not candidates:
        raise RuntimeError("Gemini returned no candidates")
    parts = candidates[0].get("content", {}).get("parts") or []
    if not parts:
        raise RuntimeError("Gemini returned empty content parts")
    return str(parts[0].get("text", "")).strip()


def _call_openai_compatible(
    url: str,
    api_key: str,
    model: str,
    prompt: str,
    json_mode: bool = False,
    timeout_s: int = DEFAULT_TIMEOUT_S,
    extra_headers: dict[str, str] | None = None,
) -> str:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if extra_headers:
        headers.update(extra_headers)

    body: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.35,
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}

    resp = requests.post(url, headers=headers, json=body, timeout=timeout_s)
    resp.raise_for_status()
    data = resp.json()
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError(f"Provider returned no choices for model {model}")
    return str(choices[0].get("message", {}).get("content", "")).strip()


def _call_groq(prompt: str, json_mode: bool = False, timeout_s: int = DEFAULT_TIMEOUT_S) -> str:
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key or api_key.startswith("your_"):
        raise RuntimeError("GROQ_API_KEY is not configured")
    model = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip()
    return _call_openai_compatible(
        url="https://api.groq.com/openai/v1/chat/completions",
        api_key=api_key,
        model=model,
        prompt=prompt,
        json_mode=json_mode,
        timeout_s=timeout_s,
    )


def _call_openrouter(prompt: str, json_mode: bool = False, timeout_s: int = DEFAULT_TIMEOUT_S) -> str:
    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not api_key or api_key.startswith("your_"):
        raise RuntimeError("OPENROUTER_API_KEY is not configured")
    model = os.getenv("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free").strip()
    return _call_openai_compatible(
        url="https://openrouter.ai/api/v1/chat/completions",
        api_key=api_key,
        model=model,
        prompt=prompt,
        json_mode=json_mode,
        timeout_s=timeout_s,
        extra_headers={"HTTP-Referer": "https://localhost", "X-Title": "LinkedIn-Outreach-Automation"},
    )


def _get_provider_caller(provider: str):
    mapping = {
        "gemini": _call_gemini,
        "groq": _call_groq,
        "openrouter": _call_openrouter,
    }
    return mapping.get(provider)


def _invoke_with_retry(
    provider: str,
    prompt: str,
    json_mode: bool,
    timeout_s: int = DEFAULT_TIMEOUT_S,
    max_retries: int = 2,
) -> str:
    caller = _get_provider_caller(provider)
    if caller is None:
        raise RuntimeError(f"Unknown LLM provider: {provider}")
    backoffs = (2.0, 5.0)
    last_exc: Exception | None = None

    for attempt in range(max_retries + 1):
        try:
            return caller(prompt, json_mode=json_mode, timeout_s=timeout_s)
        except requests.HTTPError as exc:
            last_exc = exc
            status = exc.response.status_code if exc.response is not None else 0
            if status in (429, 500, 502, 503, 504) and attempt < max_retries:
                wait_s = backoffs[min(attempt, len(backoffs) - 1)]
                logger.warning("Provider %s HTTP %s; retrying in %.1fs", provider, status, wait_s)
                time.sleep(wait_s)
                continue
            raise
        except RuntimeError:
            # Missing API key or structural empty response -> fail over immediately
            raise
        except Exception as exc:
            last_exc = exc
            if attempt < max_retries:
                wait_s = backoffs[min(attempt, len(backoffs) - 1)]
                logger.warning("Provider %s error (%s); retrying in %.1fs", provider, exc, wait_s)
                time.sleep(wait_s)
                continue
            raise

    assert last_exc is not None
    raise last_exc


def generate_text(
    prompt: str,
    preferred_chain: list[str] | None = None,
    timeout_s: int = DEFAULT_TIMEOUT_S,
) -> tuple[str, str]:
    """Generate plain text using the first available provider in the fallback chain.

    Returns ``(text, provider_name)``.
    """
    chain = preferred_chain or DEFAULT_CHAIN
    errors: list[str] = []

    for provider in chain:
        if _get_provider_caller(provider) is None:
            continue
        try:
            output = _invoke_with_retry(provider, prompt, json_mode=False, timeout_s=timeout_s)
            if output:
                return output, provider
            errors.append(f"{provider}: empty response")
        except Exception as exc:
            errors.append(f"{provider}: {exc}")
            logger.warning("LLM text call failed on %s: %s", provider, exc)

    raise RuntimeError("All LLM providers failed: " + " | ".join(errors))


def generate_json(
    prompt: str,
    required_keys: list[str],
    preferred_chain: list[str] | None = None,
    timeout_s: int = DEFAULT_TIMEOUT_S,
) -> tuple[dict[str, Any], str]:
    """Generate and validate a structured JSON object via the LLM fallback chain.

    Returns ``(payload_dict, provider_name)``.
    """
    chain = preferred_chain or DEFAULT_CHAIN
    errors: list[str] = []

    for provider in chain:
        if _get_provider_caller(provider) is None:
            continue
        try:
            raw = _invoke_with_retry(provider, prompt, json_mode=True, timeout_s=timeout_s)
            cleaned = _strip_json_fences(raw)
            payload = json.loads(cleaned)
            if not isinstance(payload, dict):
                raise ValueError("LLM output JSON is not an object")
            missing = [k for k in required_keys if k not in payload]
            if missing:
                raise ValueError(f"Missing required JSON keys: {missing}")
            return payload, provider
        except Exception as exc:
            errors.append(f"{provider}: {exc}")
            logger.warning("LLM JSON call failed on %s: %s", provider, exc)

    raise RuntimeError("All LLM providers failed for JSON generation: " + " | ".join(errors))
