"""Background sweeps for 3-tier alert escalation & Loss-of-Signal (LOS) Watchdog."""

from __future__ import annotations

import logging
import time
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.alerts.models import AlertInstance
from apps.alerts.services.firing import fire_or_keep_alert
from apps.alerts.services.mutes import is_slot_muted
from apps.alerts.services.notifications import NotificationDispatcher
from apps.alerts.services.redis_keys import (
    alert_paused_key,
    config_int,
    get_redis_client,
    los_suppress_key,
)
from apps.alerts.services.subscriptions import resolve_recipients_for_alert
from apps.devices.models import SensorSlot
from apps.tenants.context import admin_alias, tenant_context

logger = logging.getLogger(__name__)


def run_escalation_sweep(*, now=None, redis_client=None) -> dict:
    """Escalate unacknowledged ACTIVE_TIER_1 -> TIER_2 (15m) -> TIER_3 (30m)."""
    r = redis_client or get_redis_client()
    cur_dt = now or timezone.now()
    tier2_cutoff = cur_dt - timedelta(minutes=config_int("escalation_tier2_min", 15))
    tier3_cutoff = cur_dt - timedelta(minutes=config_int("escalation_tier3_min", 30))

    alias = admin_alias()
    candidates = list(
        AlertInstance.objects.using(alias)
        .filter(status__in=["ACTIVE_TIER_1", "ACTIVE_TIER_2", "ACKNOWLEDGED"])
        .exclude(alert_type="LIVE_LOCKOUT")
        .order_by("triggered_at")[:500]
    )

    to_tier2 = 0
    to_tier3 = 0

    for cand in candidates:
        aid = str(cand.alert_id)
        if r.get(alert_paused_key(aid)):
            continue

        # After pause expires on an ACKNOWLEDGED alert, resume from TIER_2 if >= tier2_cutoff else keep
        new_status = None
        new_tier = None
        if cand.status in {"ACTIVE_TIER_1", "ACKNOWLEDGED"} and cand.triggered_at <= tier3_cutoff:
            new_status = "ACTIVE_TIER_3"
            new_tier = 3
        elif cand.status == "ACTIVE_TIER_2" and (cand.escalated_tier2_at or cand.triggered_at) <= tier3_cutoff:
            new_status = "ACTIVE_TIER_3"
            new_tier = 3
        elif cand.status == "ACTIVE_TIER_1" and cand.triggered_at <= tier2_cutoff:
            new_status = "ACTIVE_TIER_2"
            new_tier = 2

        if new_status is None:
            continue

        with transaction.atomic(), tenant_context(cand.org_id):
            alert = AlertInstance.objects.select_for_update().get(pk=cand.pk)
            if alert.status == "RESOLVED":
                continue
            alert.status = new_status
            update_fields = ["status"]
            if new_tier == 2 and alert.escalated_tier2_at is None:
                alert.escalated_tier2_at = cur_dt
                update_fields.append("escalated_tier2_at")
                to_tier2 += 1
            elif new_tier == 3:
                if alert.escalated_tier2_at is None:
                    alert.escalated_tier2_at = cur_dt
                    update_fields.append("escalated_tier2_at")
                alert.escalated_tier3_at = cur_dt
                update_fields.append("escalated_tier3_at")
                to_tier3 += 1
            alert.save(update_fields=update_fields)

            slot = SensorSlot.objects.filter(pk=alert.slot_id).only("group_id").first()
            recipients = resolve_recipients_for_alert(
                str(alert.org_id),
                alert.slot_id,
                severity=alert.severity,
                tier=new_tier,
                group_id=slot.group_id if slot else None,
            )

        NotificationDispatcher.dispatch(
            org_id=str(alert.org_id),
            slot_id=alert.slot_id,
            alert_id=aid,
            alert_type=alert.alert_type,
            severity=alert.severity,
            status=new_status,
            message=f"Escalated to Tier {new_tier}: {alert.message}",
            tier=new_tier,
            recipients=recipients,
            event="ALERT_ESCALATED",
        )

    return {"escalated_tier2": to_tier2, "escalated_tier3": to_tier3}


def mark_redis_restart_suppression(*, redis_client=None) -> int:
    """Activate LOS suppression window cleanly after a cold Redis restart."""
    r = redis_client or get_redis_client()
    mins = config_int("los_suppress_after_redis_restart_min", 10)
    sec = max(60, mins * 60)
    r.set(los_suppress_key(), str(int(time.time())), ex=sec)
    return sec


def run_los_watchdog_sweep(*, now_ts: int | None = None, redis_client=None) -> dict:
    """Detect PROVISIONED SensorSlots silent beyond `sensor_status_ttl_sec` (180s)."""
    r = redis_client or get_redis_client()
    if r.get(los_suppress_key()):
        return {"checked": 0, "offline_fired": 0, "suppressed_restart": True}

    cur_ts = int(now_ts if now_ts is not None else time.time())
    stale_ttl = config_int("sensor_status_ttl_sec", 180)
    alias = admin_alias()

    slots = list(
        SensorSlot.objects.using(alias)
        .filter(provisioning_status="PROVISIONED", active_unit__isnull=False)
        .values("id", "org_id", "group_id", "name", "active_unit_id")
    )

    offline_fired = 0
    for s in slots:
        slot_id = s["id"]
        org_id = str(s["org_id"])
        unit_id = s["active_unit_id"]

        last_seen_raw = r.get(f"slot:last_seen:{slot_id}")
        unit_status = r.hgetall(f"unit:status:{unit_id}") or {}
        lwt_offline = unit_status.get("state") == "OFFLINE"

        is_stale = False
        if last_seen_raw is not None:
            try:
                if cur_ts - int(float(last_seen_raw)) > stale_ttl:
                    is_stale = True
            except (TypeError, ValueError):
                is_stale = True
        elif lwt_offline:
            is_stale = True
        else:
            # Never seen yet cleanly since Redis boot — skip unless unit previously bound > TTL
            continue

        if not is_stale:
            continue

        with tenant_context(org_id):
            if is_slot_muted(org_id, slot_id, group_id=s["group_id"]):
                continue

        _alert, created = fire_or_keep_alert(
            org_id=org_id,
            slot_id=slot_id,
            alert_type="DEVICE_OFFLINE",
            metric_code=None,
            severity="CRITICAL",
            message=f"Loss of Signal on slot '{s['name']}' (unit={unit_id}, silent > {stale_ttl}s)",
        )
        if created:
            offline_fired += 1

    return {"checked": len(slots), "offline_fired": offline_fired, "suppressed_restart": False}
