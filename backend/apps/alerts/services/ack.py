"""Alert acknowledgement service initiating temporary escalation pause."""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from apps.alerts.models import AlertAcknowledgement, AlertInstance
from apps.alerts.services.redis_keys import alert_paused_key, config_int, get_redis_client
from apps.auditing.models import AccountActivityLog
from apps.tenants.context import tenant_context


def acknowledge_alert(
    alert: AlertInstance,
    *,
    actor,
    note: str = "",
    redis_client=None,
) -> AlertInstance:
    """Acknowledge alert, record audit entry, and set Redis escalation pause TTL."""
    now = timezone.now()
    pause_mins = config_int("alert_acknowledgement_pause_minutes", 15)
    pause_sec = max(60, pause_mins * 60)

    with transaction.atomic(), tenant_context(alert.org_id):
        locked = AlertInstance.objects.select_for_update().get(pk=alert.pk)
        if locked.status == "RESOLVED":
            raise ValueError("cannot acknowledge an already RESOLVED alert")
        locked.status = "ACKNOWLEDGED"
        locked.acknowledged_at = now
        locked.save(update_fields=["status", "acknowledged_at"])

        AlertAcknowledgement.objects.create(
            org_id=locked.org_id,
            alert=locked,
            acknowledged_by=actor,
            note=note or None,
        )
        AccountActivityLog.objects.create(
            actor=actor,
            org_id=locked.org_id,
            slot_id=locked.slot_id,
            action="ALERT_ACKNOWLEDGED",
            details={"alert_id": str(locked.alert_id), "pause_minutes": pause_mins, "note": note},
        )

    r = redis_client or get_redis_client()
    r.set(alert_paused_key(str(alert.alert_id)), "1", ex=pause_sec)
    return locked
