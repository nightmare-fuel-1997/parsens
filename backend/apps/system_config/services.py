"""Cached read helpers for `SystemConfiguration` tunable runtime settings."""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

CACHE_TTL_SEC = 60
_CACHE_KEY_PREFIX = "sys_cfg:"
_MISSING = "__parsense_missing__"


def invalidate_config_cache(key: str) -> None:
    """Drop the cached `SystemConfiguration` entry for `key` (best-effort)."""
    try:
        from django.core.cache import cache

        cache.delete(f"{_CACHE_KEY_PREFIX}{key}")
    except Exception:
        pass


def get_config_raw(key: str) -> str | None:
    """Fetch `SystemConfiguration.value` for `key` with a 60s Django cache layer."""
    cache_key = f"{_CACHE_KEY_PREFIX}{key}"
    try:
        from django.core.cache import cache

        cached = cache.get(cache_key)
        if cached is not None:
            return None if cached == _MISSING else str(cached)
    except Exception:
        cache = None  # type: ignore[assignment]

    try:
        from apps.system_config.models import SystemConfiguration

        raw = (
            SystemConfiguration.objects.filter(key=key)
            .values_list("value", flat=True)
            .first()
        )
    except Exception:
        return None

    try:
        if cache is not None:
            cache.set(cache_key, _MISSING if raw is None else str(raw), timeout=CACHE_TTL_SEC)
    except Exception:
        pass

    return None if raw is None else str(raw)


def get_config_int(
    key: str,
    default: int,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int:
    """Fetch an integer setting with optional bounds and safe fallback."""
    raw = get_config_raw(key)
    if raw is None:
        return default
    try:
        val = int(str(raw).strip())
    except (TypeError, ValueError):
        logger.warning("invalid integer SystemConfiguration %s=%r; using default=%s", key, raw, default)
        return default
    if minimum is not None and val < minimum:
        return minimum
    if maximum is not None and val > maximum:
        return maximum
    return val


def get_config_float(
    key: str,
    default: float,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    """Fetch a float setting with optional bounds and safe fallback."""
    raw = get_config_raw(key)
    if raw is None:
        return default
    try:
        val = float(str(raw).strip())
    except (TypeError, ValueError):
        logger.warning("invalid float SystemConfiguration %s=%r; using default=%s", key, raw, default)
        return default
    if minimum is not None and val < minimum:
        return minimum
    if maximum is not None and val > maximum:
        return maximum
    return val
