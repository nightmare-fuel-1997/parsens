"""Celery tasks for alerts escalation, LOS watchdog, threshold recache & notifications."""

from __future__ import annotations

import logging
import uuid

from celery import shared_task

from apps.alerts.services.rebuild_state import rebuild_alert_runtime_state
from apps.alerts.services.redis_keys import get_redis_client
from apps.alerts.services.sweeps import run_escalation_sweep, run_los_watchdog_sweep
from apps.alerts.services.thresholds import refresh_all_thresholds_cache

logger = logging.getLogger(__name__)

_LOCK_RELEASE_LUA = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    return redis.call('DEL', KEYS[1])
end
return 0
"""


def _run_with_lock(lock_name: str, ttl_sec: int, fn):
    r = get_redis_client()
    lock_key = f"alerts:task_lock:{lock_name}"
    token = str(uuid.uuid4())
    if not r.set(lock_key, token, nx=True, ex=ttl_sec):
        return {"skipped": "locked"}
    try:
        return fn()
    finally:
        try:
            r.eval(_LOCK_RELEASE_LUA, 1, lock_key, token)
        except Exception:
            pass


@shared_task(name="alerts.rebuild_active_state_from_db", soft_time_limit=300, time_limit=360)
def rebuild_active_state_from_db() -> dict:
    return _run_with_lock(
        "rebuild_active_state_from_db",
        330,
        rebuild_alert_runtime_state,
    )


@shared_task(name="alerts.cache_daily_thresholds", soft_time_limit=300, time_limit=360)
def cache_daily_thresholds() -> dict:
    return _run_with_lock(
        "cache_daily_thresholds",
        330,
        lambda: {"slots_cached": refresh_all_thresholds_cache()},
    )


@shared_task(name="alerts.escalate_alerts", soft_time_limit=120, time_limit=150)
def escalate_alerts() -> dict:
    return _run_with_lock("escalate_alerts", 130, run_escalation_sweep)


@shared_task(name="alerts.los_watchdog_sweep", soft_time_limit=120, time_limit=150)
def los_watchdog_sweep() -> dict:
    return _run_with_lock("los_watchdog_sweep", 130, run_los_watchdog_sweep)


@shared_task(name="alerts.dispatch_notification", soft_time_limit=30, time_limit=45)
def dispatch_notification(payload: dict) -> dict:
    """Async notification queue hook (`notifications`) ready for SMS/Push gateway integration."""
    kind = payload.get("kind") or payload.get("event") or "notification"
    recipients = payload.get("recipients") or []
    logger.info("notifications queue processed kind=%s recipients=%d", kind, len(recipients))
    return {"dispatched": True, "kind": kind, "recipient_count": len(recipients)}
