"""Sustained static threshold breach & hysteresis recovery evaluation."""

from __future__ import annotations

import json
import math
import time

from apps.alerts.services.capability_profile import metric_enabled_for_slot
from apps.alerts.services.firing import fire_or_keep_alert, resolve_active_alerts
from apps.alerts.services.mutes import is_slot_muted
from apps.alerts.services.redis_keys import (
    breach_state_key,
    config_float,
    config_int,
    get_redis_client,
)
from apps.alerts.services.thresholds import get_cached_slot_thresholds


def evaluate_threshold_breaches(
    *,
    org_id: str,
    slot_id: int,
    metrics: dict[str, float],
    ts: int | None = None,
    group_id: int | None = None,
    supported_metrics: list[str] | None = None,
    muted: bool | None = None,
    open_alert_keys: set[tuple[int, str, str | None]] | None = None,
    redis_client=None,
) -> dict:
    """Evaluate sustained min/max SlotThresholds with duration & hysteresis clearance."""
    r = redis_client or get_redis_client()
    now_ts = int(ts if ts is not None else time.time())
    default_duration = config_int("breach_duration_sec", 300)
    default_hysteresis = config_float("hysteresis_buffer_units", 0.5)

    rules = get_cached_slot_thresholds(slot_id, org_id, redis_client=r)
    if not rules:
        return {"fired": [], "resolved": []}

    is_muted = is_slot_muted(org_id, slot_id, group_id=group_id) if muted is None else muted
    fired: list[str] = []
    resolved: list[str] = []

    for rule in rules:
        metric = rule["metric_code"]
        if metric not in metrics:
            continue
        if not metric_enabled_for_slot(slot_id, metric, supported_metrics=supported_metrics):
            continue

        val = float(metrics[metric])
        if not math.isfinite(val):
            continue
        min_v = rule.get("min_value")
        max_v = rule.get("max_value")
        duration_sec = (
            int(rule["breach_duration_sec"])
            if rule.get("breach_duration_sec") is not None
            else default_duration
        )
        hyst = float(rule["hysteresis"]) if rule.get("hysteresis") is not None else default_hysteresis
        severity = rule.get("severity") or "CRITICAL"
        bkey = breach_state_key(slot_id, metric)
        last_ts_key = f"breach_ts:{slot_id}:{metric}"
        last_ts_raw = r.get(last_ts_key)
        if last_ts_raw is not None:
            try:
                if now_ts < int(float(last_ts_raw)):
                    # Drop out-of-order historical frame before it mutates recovery or breach state.
                    continue
            except (TypeError, ValueError):
                pass

        direction = None
        limit = None
        if max_v is not None and val > float(max_v):
            direction = "THRESHOLD_HIGH"
            limit = float(max_v)
        elif min_v is not None and val < float(min_v):
            direction = "THRESHOLD_LOW"
            limit = float(min_v)

        recovered_any = False
        if direction != "THRESHOLD_HIGH" and (max_v is None or val <= (float(max_v) - hyst)):
            if open_alert_keys is None or (slot_id, "THRESHOLD_HIGH", metric) in open_alert_keys:
                cnt_hi = resolve_active_alerts(
                    org_id=org_id,
                    slot_id=slot_id,
                    alert_type="THRESHOLD_HIGH",
                    metric_code=metric,
                    reason="recovered_hysteresis",
                )
                if cnt_hi:
                    recovered_any = True
                    if open_alert_keys is not None:
                        open_alert_keys.discard((slot_id, "THRESHOLD_HIGH", metric))
        if direction != "THRESHOLD_LOW" and (min_v is None or val >= (float(min_v) + hyst)):
            if open_alert_keys is None or (slot_id, "THRESHOLD_LOW", metric) in open_alert_keys:
                cnt_lo = resolve_active_alerts(
                    org_id=org_id,
                    slot_id=slot_id,
                    alert_type="THRESHOLD_LOW",
                    metric_code=metric,
                    reason="recovered_hysteresis",
                )
                if cnt_lo:
                    recovered_any = True
                    if open_alert_keys is not None:
                        open_alert_keys.discard((slot_id, "THRESHOLD_LOW", metric))
        if recovered_any:
            resolved.append(metric)

        if direction is not None:
            if is_muted:
                r.delete(bkey)
                continue
            raw_state = r.get(bkey)
            state = None
            if raw_state:
                try:
                    state = json.loads(raw_state)
                except (TypeError, ValueError):
                    state = None
            if state is None or state.get("dir") != direction:
                state = {"dir": direction, "started_ts": now_ts}
            elif now_ts < int(state["started_ts"]):
                # Ignore out-of-order historical reading older than active breach start
                continue
            elapsed = now_ts - int(state["started_ts"])
            r.set(bkey, json.dumps(state), ex=max(600, duration_sec * 3))
            if elapsed >= duration_sec:
                fire_or_keep_alert(
                    org_id=org_id,
                    slot_id=slot_id,
                    alert_type=direction,
                    metric_code=metric,
                    severity=severity,
                    trigger_value=val,
                    threshold_value=limit,
                    message=f"{metric} ({val}) breached {direction} limit ({limit}) for >= {duration_sec}s",
                )
                if open_alert_keys is not None:
                    open_alert_keys.add((slot_id, direction, metric))
                fired.append(f"{metric}:{direction}")
        else:
            r.delete(bkey)

        r.set(last_ts_key, str(now_ts), ex=max(1800, duration_sec * 4))

    return {"fired": fired, "resolved": resolved}
