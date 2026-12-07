"""Alert firing & auto-recovery helpers."""

from __future__ import annotations

import logging

from django.db import transaction
from django.utils import timezone

from apps.alerts.models import AlertInstance
from apps.alerts.services.notifications import NotificationDispatcher
from apps.alerts.services.subscriptions import resolve_recipients_for_alert
from apps.devices.models import SensorSlot
from apps.monitoring.metrics import bump_alert_created, bump_alert_resolved
from apps.tenants.context import tenant_context

logger = logging.getLogger(__name__)


def fire_or_keep_alert(
    *,
    org_id: str,
    slot_id: int,
    alert_type: str,
    metric_code: str | None,
    severity: str,
    message: str,
    trigger_value: float | None = None,
    threshold_value: float | None = None,
) -> tuple[AlertInstance, bool]:
    """Create ACTIVE_TIER_1 alert if none open for `(slot, alert_type, metric_code)`."""
    with transaction.atomic(), tenant_context(org_id):
        # Lock parent SensorSlot row first so concurrent alert insertions serialize cleanly.
        slot = (
            SensorSlot.objects.select_for_update()
            .filter(org_id=org_id, pk=slot_id)
            .only("group_id")
            .first()
        )
        existing = (
            AlertInstance.objects.select_for_update()
            .filter(
                org_id=org_id,
                slot_id=slot_id,
                alert_type=alert_type,
                metric_code=metric_code,
            )
            .exclude(status="RESOLVED")
            .order_by("-triggered_at")
            .first()
        )
        if existing is not None:
            return existing, False

        group_id = slot.group_id if slot else None
        alert = AlertInstance.objects.create(
            org_id=org_id,
            slot_id=slot_id,
            alert_type=alert_type,
            metric_code=metric_code,
            severity=severity,
            status="ACTIVE_TIER_1",
            trigger_value=trigger_value,
            threshold_value=threshold_value,
            message=message,
        )
        recipients = resolve_recipients_for_alert(
            str(org_id),
            slot_id,
            severity=severity,
            tier=1,
            group_id=group_id,
        )

    bump_alert_created("1", metric_code or alert_type.lower())
    NotificationDispatcher.dispatch(
        org_id=str(org_id),
        slot_id=slot_id,
        alert_id=str(alert.alert_id),
        alert_type=alert_type,
        severity=severity,
        status=alert.status,
        message=message,
        tier=1,
        recipients=recipients,
        event="ALERT_TRIGGERED",
    )
    return alert, True


def resolve_active_alerts(
    *,
    org_id: str,
    slot_id: int,
    alert_type: str | None = None,
    metric_code: str | None = None,
    reason: str = "recovered",
) -> int:
    """Resolve matching active alerts when metric or connectivity recovers."""
    now = timezone.now()
    resolved_list: list[AlertInstance] = []
    with transaction.atomic(), tenant_context(org_id):
        qs = AlertInstance.objects.select_for_update().filter(
            org_id=org_id,
            slot_id=slot_id,
        ).exclude(status="RESOLVED")
        if alert_type is not None:
            qs = qs.filter(alert_type=alert_type)
        if metric_code is not None:
            qs = qs.filter(metric_code=metric_code)
        for alert in qs:
            tier = (
                "3"
                if alert.status == "ACTIVE_TIER_3"
                else ("2" if alert.status == "ACTIVE_TIER_2" else "1")
            )
            alert.status = "RESOLVED"
            alert.resolved_at = now
            alert.resolved_reason = reason
            alert.save(update_fields=["status", "resolved_at", "resolved_reason"])
            resolved_list.append((alert, tier))

    for alert, tier in resolved_list:
        bump_alert_resolved(tier)
        NotificationDispatcher.dispatch(
            org_id=str(org_id),
            slot_id=slot_id,
            alert_id=str(alert.alert_id),
            alert_type=alert.alert_type,
            severity=alert.severity,
            status="RESOLVED",
            message=f"Alert resolved ({reason})",
            tier=int(tier),
            event="ALERT_RESOLVED",
        )
    return len(resolved_list)
