"""Celery tasks for alerts escalation, LOS watchdog, threshold recache & notifications."""

from __future__ import annotations

import logging

from celery import shared_task

from apps.alerts.services.sweeps import run_escalation_sweep, run_los_watchdog_sweep
from apps.alerts.services.thresholds import refresh_all_thresholds_cache

logger = logging.getLogger(__name__)


@shared_task(name="alerts.cache_daily_thresholds")
def cache_daily_thresholds() -> dict:
    return {"slots_cached": refresh_all_thresholds_cache()}


@shared_task(name="alerts.escalate_alerts")
def escalate_alerts() -> dict:
    return run_escalation_sweep()


@shared_task(name="alerts.los_watchdog_sweep")
def los_watchdog_sweep() -> dict:
    return run_los_watchdog_sweep()


@shared_task(name="alerts.dispatch_notification")
def dispatch_notification(payload: dict) -> dict:
    """Async notification queue hook (`notifications`) ready for SMS/Push gateway integration."""
    kind = payload.get("kind") or payload.get("event") or "notification"
    recipients = payload.get("recipients") or []
    logger.info("notifications queue processed kind=%s recipients=%d", kind, len(recipients))
    return {"dispatched": True, "kind": kind, "recipient_count": len(recipients)}
