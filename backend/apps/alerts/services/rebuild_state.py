"""Redis alert state rebuild helper after cache flush or manual maintenance."""

from __future__ import annotations

from django.utils import timezone

from apps.alerts.models import AlertInstance
from apps.alerts.services.redis_keys import alert_paused_key, config_int, get_redis_client
from apps.alerts.services.sweeps import mark_redis_restart_suppression
from apps.alerts.services.thresholds import refresh_all_thresholds_cache
from apps.tenants.context import admin_alias


def rebuild_alert_runtime_state(*, redis_client=None) -> dict:
    """Re-seed threshold cache, restore ack pause TTLs, and arm LOS restart suppression."""
    r = redis_client or get_redis_client()
    suppress_sec = mark_redis_restart_suppression(redis_client=r)
    threshold_slots = refresh_all_thresholds_cache(redis_client=r)

    pause_mins = config_int("alert_acknowledgement_pause_minutes", 15)
    pause_sec = max(60, pause_mins * 60)
    now = timezone.now()
    ack_restored = 0
    alias = admin_alias()
    for alert in (
        AlertInstance.objects.using(alias)
        .filter(status="ACKNOWLEDGED")
        .only("alert_id", "acknowledged_at")
    ):
        if alert.acknowledged_at is None:
            rem = pause_sec
        else:
            elapsed = max(0, int((now - alert.acknowledged_at).total_seconds()))
            rem = pause_sec - elapsed
        if rem > 0:
            r.set(alert_paused_key(str(alert.alert_id)), "1", ex=rem)
            ack_restored += 1

    return {
        "los_suppress_sec": suppress_sec,
        "threshold_slots_cached": threshold_slots,
        "acknowledged_paused_restored": ack_restored,
    }
