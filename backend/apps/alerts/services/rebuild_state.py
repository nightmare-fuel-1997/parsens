"""Redis alert state rebuild helper after cache flush or manual maintenance."""

from __future__ import annotations

from apps.alerts.services.sweeps import mark_redis_restart_suppression
from apps.alerts.services.thresholds import refresh_all_thresholds_cache


def rebuild_alert_runtime_state(*, redis_client=None) -> dict:
    """Re-seed threshold cache and arm LOS restart suppression window safely."""
    suppress_sec = mark_redis_restart_suppression(redis_client=redis_client)
    threshold_slots = refresh_all_thresholds_cache(redis_client=redis_client)
    return {"los_suppress_sec": suppress_sec, "threshold_slots_cached": threshold_slots}
