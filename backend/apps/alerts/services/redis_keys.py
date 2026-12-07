"""Canonical Redis keys and tunable lookup helpers for Parsense alert engine."""

from __future__ import annotations

import os

import redis

_redis_client = None


def get_redis_client():
    global _redis_client
    if _redis_client is None:
        url = os.environ.get("REDIS_URL", "redis://:dev_redis_password@localhost:6379")
        _redis_client = redis.Redis.from_url(url, decode_responses=True)
    return _redis_client


def set_redis_client(client) -> None:
    global _redis_client
    _redis_client = client


def config_float(key: str, default: float) -> float:
    try:
        from apps.system_config.models import SystemConfiguration

        raw = SystemConfiguration.objects.filter(key=key).values_list("value", flat=True).first()
        if raw is not None:
            return float(str(raw).strip())
    except Exception:
        pass
    return default


def config_int(key: str, default: int) -> int:
    try:
        from apps.system_config.models import SystemConfiguration

        raw = SystemConfiguration.objects.filter(key=key).values_list("value", flat=True).first()
        if raw is not None:
            return int(str(raw).strip())
    except Exception:
        pass
    return default


def slot_threshold_key(slot_id: int | str) -> str:
    return f"thresh:slot:{slot_id}"


def breach_state_key(slot_id: int | str, metric_code: str) -> str:
    return f"breach:{slot_id}:{metric_code}"


def velocity_baseline_key(slot_id: int | str, metric_code: str) -> str:
    return f"vel:base:{slot_id}:{metric_code}"


def velocity_grace_key(slot_id: int | str, metric_code: str) -> str:
    return f"vel:grace:{slot_id}:{metric_code}"


def alert_paused_key(alert_id: str) -> str:
    return f"alert:paused:{alert_id}"


def los_suppress_key() -> str:
    return "los:redis_restart_suppress"


def live_lockout_streak_key(slot_id: int | str) -> str:
    return f"live:lockout_streak:{slot_id}"


def live_lockout_last_sid_key(slot_id: int | str) -> str:
    return f"live:lockout_sid:{slot_id}"


def live_lockout_notify_cooldown_key(slot_id: int | str) -> str:
    return f"live:lockout_notified:{slot_id}"
