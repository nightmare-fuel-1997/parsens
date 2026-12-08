"""Daily reconciliation helper summarizing telemetry, alerts & command health."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from django.utils import timezone

from apps.alerts.models import AlertInstance
from apps.common.jalali import TEHRAN_TZ
from apps.devices.models import SensorSlot
from apps.provisioning.models import DeviceCommand
from apps.telemetry.models import SensorTelemetry


def daily_reconciliation(org_id: str, *, target_day: date | None = None, allowed_slots: set[int] | None = None) -> dict:
    day = target_day or timezone.now().astimezone(TEHRAN_TZ).date()
    start_dt = datetime(day.year, day.month, day.day, tzinfo=TEHRAN_TZ)
    end_dt = start_dt + timedelta(days=1)

    slots_qs = SensorSlot.objects.filter(org_id=org_id, provisioning_status="PROVISIONED")
    tel_qs = SensorTelemetry.objects.filter(
        org_id=org_id, server_received_ts__gte=start_dt, server_received_ts__lt=end_dt
    )
    alerts_qs = AlertInstance.objects.filter(org_id=org_id, triggered_at__gte=start_dt, triggered_at__lt=end_dt)
    open_alerts_qs = AlertInstance.objects.filter(org_id=org_id).exclude(status="RESOLVED")
    cmds_qs = DeviceCommand.objects.filter(org_id=org_id, created_at__gte=start_dt, created_at__lt=end_dt)

    if allowed_slots is not None:
        slots_qs = slots_qs.filter(pk__in=allowed_slots)
        tel_qs = tel_qs.filter(slot_id__in=allowed_slots)
        alerts_qs = alerts_qs.filter(slot_id__in=allowed_slots)
        open_alerts_qs = open_alerts_qs.filter(slot_id__in=allowed_slots)
        cmds_qs = cmds_qs.filter(slot_id__in=allowed_slots)

    return {
        "day": day.isoformat(),
        "org_id": str(org_id),
        "provisioned_slots": slots_qs.count(),
        "telemetry_rows": tel_qs.count(),
        "alerts_triggered": alerts_qs.count(),
        "open_alerts": open_alerts_qs.count(),
        "commands_issued": cmds_qs.count(),
        "commands_timed_out": cmds_qs.filter(status="TIMED_OUT").count(),
    }
