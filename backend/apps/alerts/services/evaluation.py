"""Unified inline alert evaluation called post-persist on each telemetry batch."""

from __future__ import annotations

import logging
import time

from django.utils import timezone

from apps.alerts.models import AlertInstance, MaintenanceMute
from apps.alerts.services.breach import evaluate_threshold_breaches
from apps.alerts.services.firing import fire_or_keep_alert, resolve_active_alerts
from apps.alerts.services.redis_keys import get_redis_client
from apps.alerts.services.velocity import evaluate_velocity_for_metrics
from apps.devices.models import SensorSlot
from apps.monitoring.metrics import observe_alert_eval_latency
from apps.tenants.context import tenant_context

logger = logging.getLogger(__name__)


def evaluate_telemetry_batch(items: list[dict], *, redis_client=None) -> dict:
    """Evaluate velocity spikes, static breaches, sensor faults & online recovery."""
    t0 = time.monotonic()
    r = redis_client or get_redis_client()
    velocity_fired = 0
    breach_fired = 0
    faults_fired = 0

    if not items:
        observe_alert_eval_latency(time.monotonic() - t0)
        return {"evaluated": 0, "velocity_fired": 0, "breach_fired": 0, "faults_fired": 0}

    now_dt = timezone.now()
    by_org: dict[str, list[dict]] = {}
    for item in items:
        by_org.setdefault(str(item["org_id"]), []).append(item)

    for org_id, org_items in by_org.items():
        slot_ids = list({int(it["slot_id"]) for it in org_items})
        with tenant_context(org_id):
            slots_map = {
                s["id"]: s
                for s in SensorSlot.objects.filter(org_id=org_id, pk__in=slot_ids).values(
                    "id", "group_id", "supported_metrics"
                )
            }
            open_alerts = set(
                AlertInstance.objects.filter(org_id=org_id, slot_id__in=slot_ids)
                .exclude(status="RESOLVED")
                .values_list("slot_id", "alert_type", "metric_code")
            )
            active_mutes = list(
                MaintenanceMute.objects.filter(
                    org_id=org_id,
                    starts_at__lte=now_dt,
                    ends_at__gte=now_dt,
                ).values("group_id", "slot_id")
            )
            org_muted = any(m["group_id"] is None and m["slot_id"] is None for m in active_mutes)
            muted_slots = {m["slot_id"] for m in active_mutes if m["slot_id"] is not None}
            muted_groups = {m["group_id"] for m in active_mutes if m["group_id"] is not None}

        for item in org_items:
            try:
                slot_id = int(item["slot_id"])
                ts = int(item.get("ts") or time.time())
                metrics = dict(item.get("metrics") or {})
                errors = list(item.get("errors") or [])

                slot = slots_map.get(slot_id)
                group_id = slot["group_id"] if slot else None
                supported = slot["supported_metrics"] if slot else ["temp", "humidity"]
                item_muted = org_muted or (slot_id in muted_slots) or (
                    group_id is not None and group_id in muted_groups
                )

                # Valid reading received -> resolve open DEVICE_OFFLINE alert only when one exists
                if (slot_id, "DEVICE_OFFLINE", None) in open_alerts:
                    resolve_active_alerts(
                        org_id=org_id,
                        slot_id=slot_id,
                        alert_type="DEVICE_OFFLINE",
                        reason="telemetry_resumed",
                    )
                    open_alerts.discard((slot_id, "DEVICE_OFFLINE", None))

                # Hardware sensor fault handling (`err: ["temp"]`)
                for bad_metric in errors:
                    _, created = fire_or_keep_alert(
                        org_id=org_id,
                        slot_id=slot_id,
                        alert_type="SENSOR_FAULT",
                        metric_code=bad_metric,
                        severity="CRITICAL",
                        message=f"Hardware sensor fault reported for '{bad_metric}'",
                    )
                    open_alerts.add((slot_id, "SENSOR_FAULT", bad_metric))
                    if created:
                        faults_fired += 1

                for healthy_metric in metrics:
                    if healthy_metric not in errors and (slot_id, "SENSOR_FAULT", healthy_metric) in open_alerts:
                        resolve_active_alerts(
                            org_id=org_id,
                            slot_id=slot_id,
                            alert_type="SENSOR_FAULT",
                            metric_code=healthy_metric,
                            reason="sensor_recovered",
                        )
                        open_alerts.discard((slot_id, "SENSOR_FAULT", healthy_metric))

                vel_res = evaluate_velocity_for_metrics(
                    org_id=org_id,
                    slot_id=slot_id,
                    metrics=metrics,
                    ts=ts,
                    is_live_frame=False,
                    supported_metrics=supported,
                    redis_client=r,
                )
                for m_fired in vel_res["fired"]:
                    open_alerts.add((slot_id, "VELOCITY_SPIKE", m_fired))
                velocity_fired += len(vel_res["fired"])

                br_res = evaluate_threshold_breaches(
                    org_id=org_id,
                    slot_id=slot_id,
                    metrics=metrics,
                    ts=ts,
                    group_id=group_id,
                    supported_metrics=supported,
                    muted=item_muted,
                    open_alert_keys=open_alerts,
                    redis_client=r,
                )
                breach_fired += len(br_res["fired"])
            except Exception:
                logger.exception(
                    "alert_eval_item_failed org=%s slot=%s",
                    org_id,
                    item.get("slot_id"),
                )

    observe_alert_eval_latency(time.monotonic() - t0)
    return {
        "evaluated": len(items),
        "velocity_fired": velocity_fired,
        "breach_fired": breach_fired,
        "faults_fired": faults_fired,
    }
