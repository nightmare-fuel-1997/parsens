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
_ESCALATION_BATCH_SIZE = 500
_TIER_RANK = {"ACTIVE_TIER_1": 1, "ACTIVE_TIER_2": 2, "ACTIVE_TIER_3": 3}


def _compute_escalation_target(
    alert: AlertInstance,
    *,
    tier2_cutoff,
    tier3_cutoff,
    tier3_from_start_cutoff,
) -> tuple[str | None, int | None, bool]:
    """Compute target tier and whether escalation notifications should fire."""
    if alert.status == "ACKNOWLEDGED" and alert.escalated_tier3_at is not None:
        return "ACTIVE_TIER_3", 3, False

    if alert.status == "ACTIVE_TIER_2" or (
        alert.status == "ACKNOWLEDGED" and alert.escalated_tier2_at is not None
    ):
        tier2_anchor = alert.escalated_tier2_at or alert.triggered_at
        if tier2_anchor <= tier3_cutoff:
            return "ACTIVE_TIER_3", 3, True
        if alert.status == "ACKNOWLEDGED":
            return "ACTIVE_TIER_2", 2, False
        return None, None, False

    if alert.triggered_at <= tier3_from_start_cutoff:
        return "ACTIVE_TIER_3", 3, True
    if alert.triggered_at <= tier2_cutoff:
        return "ACTIVE_TIER_2", 2, True
    if alert.status == "ACKNOWLEDGED":
        return "ACTIVE_TIER_1", 1, False
    return None, None, False


def _iter_escalation_candidates(alias: str):
    """Yield unresolved non-lockout alerts in deterministic batches without [:500] starvation."""
    last_triggered = None
    last_id = None
    while True:
        qs = (
            AlertInstance.objects.using(alias)
            .filter(status__in=["ACTIVE_TIER_1", "ACTIVE_TIER_2", "ACKNOWLEDGED"])
            .exclude(alert_type="LIVE_LOCKOUT")
            .order_by("triggered_at", "alert_id")
        )
        if last_triggered is not None and last_id is not None:
            from django.db.models import Q

            qs = qs.filter(
                Q(triggered_at__gt=last_triggered)
                | (Q(triggered_at=last_triggered) & Q(alert_id__gt=last_id))
            )
        batch = list(qs[:_ESCALATION_BATCH_SIZE])
        if not batch:
            break
        for row in batch:
            yield row
        if len(batch) < _ESCALATION_BATCH_SIZE:
            break
        last_triggered = batch[-1].triggered_at
        last_id = batch[-1].alert_id


def run_escalation_sweep(*, now=None, redis_client=None) -> dict:
    """Escalate unacknowledged ACTIVE_TIER_1 -> TIER_2 (15m) -> TIER_3 (30m)."""
    r = redis_client or get_redis_client()
    cur_dt = now or timezone.now()
    tier2_min = config_int("escalation_tier2_min", 15)
    tier3_min = config_int("escalation_tier3_min", 30)
    tier2_cutoff = cur_dt - timedelta(minutes=tier2_min)
    tier3_cutoff = cur_dt - timedelta(minutes=tier3_min)
    tier3_from_start_cutoff = cur_dt - timedelta(minutes=tier2_min + tier3_min)

    alias = admin_alias()
    to_tier2 = 0
    to_tier3 = 0

    for cand in _iter_escalation_candidates(alias):
        aid = str(cand.alert_id)
        if r.get(alert_paused_key(aid)):
            continue

        new_status, _, _ = _compute_escalation_target(
            cand,
            tier2_cutoff=tier2_cutoff,
            tier3_cutoff=tier3_cutoff,
            tier3_from_start_cutoff=tier3_from_start_cutoff,
        )
        if new_status is None:
            continue

        recipients = None
        dispatched_tier = None
        final_status = None
        with transaction.atomic(), tenant_context(cand.org_id):
            alert = AlertInstance.objects.select_for_update().get(pk=cand.pk)
            if alert.status == "RESOLVED" or r.get(alert_paused_key(aid)):
                continue

            new_status, new_tier, should_escalate = _compute_escalation_target(
                alert,
                tier2_cutoff=tier2_cutoff,
                tier3_cutoff=tier3_cutoff,
                tier3_from_start_cutoff=tier3_from_start_cutoff,
            )
            if new_status is None or alert.status == new_status:
                continue
            if alert.status != "ACKNOWLEDGED" and _TIER_RANK.get(new_status, 0) <= _TIER_RANK.get(alert.status, 0):
                continue

            final_status = new_status
            alert.status = new_status
            update_fields = ["status"]
            if should_escalate and new_tier == 2 and alert.escalated_tier2_at is None:
                alert.escalated_tier2_at = cur_dt
                update_fields.append("escalated_tier2_at")
                to_tier2 += 1
                dispatched_tier = 2
            elif should_escalate and new_tier == 3:
                if alert.escalated_tier2_at is None:
                    alert.escalated_tier2_at = cur_dt
                    update_fields.append("escalated_tier2_at")
                if alert.escalated_tier3_at is None:
                    alert.escalated_tier3_at = cur_dt
                    update_fields.append("escalated_tier3_at")
                to_tier3 += 1
                dispatched_tier = 3
            alert.save(update_fields=update_fields)

            if dispatched_tier is not None:
                slot = SensorSlot.objects.filter(pk=alert.slot_id).only("group_id").first()
                recipients = resolve_recipients_for_alert(
                    str(alert.org_id),
                    alert.slot_id,
                    severity=alert.severity,
                    tier=dispatched_tier,
                    group_id=slot.group_id if slot else None,
                )

        if dispatched_tier is not None and final_status is not None:
            NotificationDispatcher.dispatch(
                org_id=str(alert.org_id),
                slot_id=alert.slot_id,
                alert_id=aid,
                alert_type=alert.alert_type,
                severity=alert.severity,
                status=final_status,
                message=f"Escalated to Tier {dispatched_tier}: {alert.message}",
                tier=dispatched_tier,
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
        .values(
            "id",
            "org_id",
            "group_id",
            "name",
            "report_interval_sec",
            "active_unit_id",
            "active_unit__last_reported_at",
            "active_unit__bound_at",
        )
    )
    open_offline_slots = set(
        AlertInstance.objects.using(alias)
        .filter(alert_type="DEVICE_OFFLINE")
        .exclude(status="RESOLVED")
        .values_list("slot_id", flat=True)
    )

    offline_fired = 0
    for s in slots:
        slot_id = s["id"]
        if slot_id in open_offline_slots:
            continue
        org_id = str(s["org_id"])
        unit_id = s["active_unit_id"]
        slot_ttl = max(stale_ttl, int(s.get("report_interval_sec") or 60) * 3)

        last_seen_raw = r.get(f"slot:last_seen:{slot_id}")
        unit_status = r.hgetall(f"unit:status:{unit_id}") or {}
        lwt_offline = unit_status.get("state") == "OFFLINE"

        is_stale = lwt_offline
        if not is_stale and last_seen_raw is not None:
            try:
                if cur_ts - int(float(last_seen_raw)) > slot_ttl:
                    is_stale = True
            except (TypeError, ValueError):
                is_stale = True
        elif not is_stale:
            fallback_dt = s.get("active_unit__last_reported_at") or s.get("active_unit__bound_at")
            if fallback_dt is not None:
                fallback_ts = int(fallback_dt.timestamp())
                if cur_ts >= fallback_ts and (cur_ts - fallback_ts) > slot_ttl:
                    is_stale = True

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
            message=f"Loss of Signal on slot '{s['name']}' (unit={unit_id}, silent > {slot_ttl}s)",
        )
        if created:
            offline_fired += 1

    return {"checked": len(slots), "offline_fired": offline_fired, "suppressed_restart": False}
