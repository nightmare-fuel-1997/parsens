"""Unified inline alert evaluation called post-persist on each telemetry batch."""

from __future__ import annotations

import logging
import time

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

    for item in items:
        org_id = str(item["org_id"])
        slot_id = int(item["slot_id"])
        ts = int(item.get("ts") or time.time())
        metrics = dict(item.get("metrics") or {})
        errors = list(item.get("errors") or [])

        with tenant_context(org_id):
            slot = (
                SensorSlot.objects.filter(org_id=org_id, pk=slot_id)
                .values("group_id", "supported_metrics")
                .first()
            )
            group_id = slot["group_id"] if slot else None
            supported = slot["supported_metrics"] if slot else ["temp", "humidity"]

            # Valid reading received -> auto-resolve any open DEVICE_OFFLINE alert
            resolve_active_alerts(
                org_id=org_id,
                slot_id=slot_id,
                alert_type="DEVICE_OFFLINE",
                reason="telemetry_resumed",
            )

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
                if created:
                    faults_fired += 1

            for healthy_metric in metrics:
                if healthy_metric not in errors:
                    resolve_active_alerts(
                        org_id=org_id,
                        slot_id=slot_id,
                        alert_type="SENSOR_FAULT",
                        metric_code=healthy_metric,
                        reason="sensor_recovered",
                    )

            vel_res = evaluate_velocity_for_metrics(
                org_id=org_id,
                slot_id=slot_id,
                metrics=metrics,
                ts=ts,
                is_live_frame=False,
                supported_metrics=supported,
                redis_client=r,
            )
            velocity_fired += len(vel_res["fired"])

            br_res = evaluate_threshold_breaches(
                org_id=org_id,
                slot_id=slot_id,
                metrics=metrics,
                ts=ts,
                group_id=group_id,
                supported_metrics=supported,
                redis_client=r,
            )
            breach_fired += len(br_res["fired"])

    observe_alert_eval_latency(time.monotonic() - t0)
    return {
        "evaluated": len(items),
        "velocity_fired": velocity_fired,
        "breach_fired": breach_fired,
        "faults_fired": faults_fired,
    }
