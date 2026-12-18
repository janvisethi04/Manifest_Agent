"""Centralized, configurable API-key and model-level fallback for Gemini integrations."""

from __future__ import annotations

import logging
import os
import time
from typing import Any, Callable, TypeVar

logger = logging.getLogger(__name__)
T = TypeVar("T")

DEFAULT_TEXT_MODELS = [
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
]

DEFAULT_IMAGE_MODELS = [
    "gemini-2.5-flash-image",
    "gemini-3.1-flash-image",
    "gemini-3.1-flash-lite-image",
]

# Tracks temporary unhealthy (kind, model) -> monotonic timestamp until recovery
_UNHEALTHY_UNTIL: dict[tuple[str, str], float] = {}


def clear_health() -> None:
    """Reset unhealthy-model circuit breaker state (used in tests)."""
    _UNHEALTHY_UNTIL.clear()


def is_healthy(kind: str, model: str) -> bool:
    """Return True if the model is not currently in a circuit-breaker cooldown."""
    until = _UNHEALTHY_UNTIL.get((kind, model), 0.0)
    if until and time.monotonic() < until:
        return False
    if until:
        _UNHEALTHY_UNTIL.pop((kind, model), None)
    return True


def mark_unhealthy(kind: str, model: str, cooldown_seconds: float) -> None:
    """Temporarily mark a model unhealthy for cooldown_seconds."""
    if cooldown_seconds > 0:
        _UNHEALTHY_UNTIL[(kind, model)] = time.monotonic() + cooldown_seconds


def get_gemini_api_keys() -> list[str]:
    """Return ordered, deduplicated [primary, secondary] Gemini API keys."""
    keys: list[str] = []
    for env_name in ("GEMINI_API_KEY", "GEMINI_API_KEY_SECONDARY", "GEMINI_FALLBACK_KEYS"):
        for val in (os.getenv(env_name) or "").split(","):
            val = val.strip()
        if val and val not in keys:
            keys.append(val)
    return keys


def get_model_chain(kind: str) -> list[str]:
    """Return ordered, deduplicated model chain for 'live', 'text', or 'image'."""
    models: list[str] = []
    if kind == "live":
        primary = (os.getenv("GEMINI_LIVE_MODEL") or "gemini-3.8-live").strip()
        if primary:
            models.append(primary)
        extra = os.getenv("GEMINI_LIVE_MODELS") or ""
        for item in extra.split(","):
            m = item.strip()
            if m and m not in models:
                models.append(m)
        return models

    if kind == "text":
        primary = (os.getenv("GEMINI_TEXT_MODEL") or "").strip()
        if primary:
            models.append(primary)
        extra = os.getenv("GEMINI_TEXT_MODELS") or ""
        candidates = [m.strip() for m in extra.split(",") if m.strip()] or DEFAULT_TEXT_MODELS
        for m in candidates:
            if m not in models:
                models.append(m)
        return models

    if kind == "image":
        primary = (os.getenv("GEMINI_IMAGE_MODEL") or "").strip()
        if primary:
            models.append(primary)
        extra = os.getenv("GEMINI_IMAGE_MODELS") or ""
        candidates = [m.strip() for m in extra.split(",") if m.strip()] or DEFAULT_IMAGE_MODELS
        for m in candidates:
            if m not in models:
                models.append(m)
        return models

    raise ValueError(f"Unknown Gemini model kind: {kind}")


def classify_gemini_error(exc: Exception) -> dict[str, Any]:
    """Classify a Gemini exception into retry/fallback/circuit-breaker policy."""
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    msg = str(exc).lower()

    if status in (401, 403) or "api key not valid" in msg or "permission_denied" in msg or "unauthenticated" in msg:
        return {
            "category": "auth",
            "retryable_same_key": False,
            "switch_model": False,
            "switch_key": True,
            "cooldown": 300.0,
        }

    if status == 404 or "not found" in msg or "not supported for" in msg:
        return {
            "category": "model_unavailable",
            "retryable_same_key": False,
            "switch_model": True,
            "switch_key": False,
            "cooldown": 600.0,
        }

    if status == 429 or "resource_exhausted" in msg or "quota" in msg or "rate limit" in msg:
        if "billing" in msg or "credit" in msg or "insufficient" in msg:
            return {
                "category": "billing_exhausted",
                "retryable_same_key": False,
                "switch_model": False,
                "switch_key": False,
                "cooldown": 600.0,
            }
        if "project" in msg:
            return {
                "category": "project_quota",
                "retryable_same_key": False,
                "switch_model": False,
                "switch_key": False,
                "cooldown": 120.0,
            }
        return {
            "category": "model_quota",
            "retryable_same_key": False,
            "switch_model": True,
            "switch_key": False,
            "cooldown": 120.0,
        }

    if status in (500, 502, 503, 504) or "unavailable" in msg or "overloaded" in msg:
        return {
            "category": "capacity",
            "retryable_same_key": True,
            "switch_model": True,
            "switch_key": True,
            "cooldown": 30.0,
        }

    if isinstance(exc, (TimeoutError, ConnectionError)) or "timeout" in msg or "timed out" in msg or "connection" in msg:
        return {
            "category": "timeout_or_connection",
            "retryable_same_key": True,
            "switch_model": True,
            "switch_key": True,
            "cooldown": 20.0,
        }

    return {
        "category": "invalid_response",
        "retryable_same_key": True,
        "switch_model": True,
        "switch_key": False,
        "cooldown": 15.0,
    }


def maybe_inject_fault(kind: str, model: str) -> None:
    """Staging-only fault injection via MANIFEST_FAULT_INJECT_GEMINI='kind:model:code'."""
    env_name = (os.getenv("MANIFEST_ENV") or os.getenv("ENVIRONMENT") or "").strip().lower()
    if env_name not in ("staging", "test", "testing") and os.getenv("TESTING") != "1":
        return
    spec = (os.getenv("MANIFEST_FAULT_INJECT_GEMINI") or "").strip()
    if not spec:
        return
    parts = spec.split(":", 2)
    if len(parts) != 3:
        return
    f_kind, f_model, f_code = parts
    if f_kind == kind and f_model in (model, "*"):
        err = RuntimeError(f"Injected staging fault {f_code} for {kind}:{model}")
        setattr(err, "status_code", int(f_code) if f_code.isdigit() else 503)
        raise err


def run_with_gemini_fallback(
    kind: str,
    fn: Callable[[str, str], T],
    *,
    max_retries_per_model: int = 1,
    base_backoff: float = 0.25,
) -> tuple[T, dict[str, Any]]:
    """Execute fn(api_key, model) across healthy models and authorized keys."""
    keys = get_gemini_api_keys()
    if not keys:
        raise RuntimeError("No GEMINI_API_KEY configured")
    models = get_model_chain(kind)
    healthy_models = [m for m in models if is_healthy(kind, m)] or models

    last_exc: Exception | None = None
    for key_idx, api_key in enumerate(keys):
        for model in healthy_models:
            for attempt in range(max_retries_per_model + 1):
                try:
                    maybe_inject_fault(kind, model)
                    result = fn(api_key, model)
                    return result, {
                        "provider": "gemini",
                        "model": model,
                        "key_slot": "primary" if key_idx == 0 else "secondary",
                    }
                except Exception as exc:
                    last_exc = exc
                    policy = classify_gemini_error(exc)
                    logger.warning(
                        "Gemini %s call failed model=%s key_slot=%s category=%s attempt=%d",
                        kind,
                        model,
                        "primary" if key_idx == 0 else "secondary",
                        policy["category"],
                        attempt + 1,
                    )
                    if policy["category"] in ("billing_exhausted", "project_quota"):
                        raise
                    if policy["retryable_same_key"] and attempt < max_retries_per_model:
                        time.sleep(base_backoff * (2 ** attempt))
                        continue
                    mark_unhealthy(kind, model, policy["cooldown"])
                    if not policy["switch_model"] and not policy["switch_key"]:
                        raise
                    break
            if last_exc and classify_gemini_error(last_exc)["category"] == "auth":
                break

    assert last_exc is not None
    raise last_exc
