"""Velocity Emergency evaluation with 60s lighter-test smart grace & Plateau Protection."""

from __future__ import annotations

import json
import math
import time

from django.db import transaction

from apps.accounts.system import get_system_user
from apps.alerts.services.capability_profile import metric_enabled_for_slot
from apps.alerts.services.firing import fire_or_keep_alert
from apps.alerts.services.redis_keys import (
    config_float,
    config_int,
    get_redis_client,
    velocity_baseline_key,
    velocity_grace_key,
)
from apps.auditing.models import AccountActivityLog
from apps.tenants.context import tenant_context

BASELINE_TTL_SEC = 240
VELOCITY_WINDOW_SEC = 75
MAX_WINDOW_SAMPLES = 120

VELOCITY_DEFAULTS = {
    "temp": ("temp_velocity_delta_60s", 5.0),
    "humidity": ("humidity_velocity_delta_60s", 15.0),
    "pressure": ("pressure_velocity_delta_60s", 5.0),
}


def evaluate_velocity_for_metrics(
    *,
    org_id: str,
    slot_id: int,
    metrics: dict[str, float],
    ts: int | None = None,
    is_live_frame: bool = False,
    supported_metrics: list[str] | None = None,
    redis_client=None,
) -> dict:
    """Evaluate rapid metric deltas while absorbing <55s lighter tests and catching plateaus.

    NOTE: Velocity emergencies deliberately BYPASS MaintenanceMute so real flash
    fires are never silenced by maintenance windows.
    """
    r = redis_client or get_redis_client()
    now_ts = int(ts if ts is not None else time.time())
    grace_sec = config_int("single_slot_spike_grace_sec", 55)

    fired: list[str] = []
    suppressed: list[str] = []

    for metric_code, raw_val in metrics.items():
        if metric_code not in VELOCITY_DEFAULTS:
            continue
        if not metric_enabled_for_slot(slot_id, metric_code, supported_metrics=supported_metrics):
            continue

        val = float(raw_val)
        if not math.isfinite(val):
            continue
        cfg_key, cfg_default = VELOCITY_DEFAULTS[metric_code]
        delta_limit = config_float(cfg_key, cfg_default)

        base_key = velocity_baseline_key(slot_id, metric_code)
        grace_key = velocity_grace_key(slot_id, metric_code)

        base_raw = r.get(base_key)
        grace_raw = r.get(grace_key)

        if not base_raw:
            if grace_raw:
                r.delete(grace_key)
            r.set(base_key, json.dumps({"val": val, "ts": now_ts, "samples": [[now_ts, val]]}), ex=BASELINE_TTL_SEC)
            continue

        try:
            base_doc = json.loads(base_raw)
            baseline_val = float(base_doc["val"])
            base_ts = int(base_doc.get("ts", 0))
        except (TypeError, ValueError, KeyError):
            if grace_raw:
                r.delete(grace_key)
            r.set(base_key, json.dumps({"val": val, "ts": now_ts, "samples": [[now_ts, val]]}), ex=BASELINE_TTL_SEC)
            continue

        grace = None
        if grace_raw:
            try:
                grace = json.loads(grace_raw)
            except (TypeError, ValueError):
                grace = None
                r.delete(grace_key)

        if grace is not None:
            started_ts = int(grace.get("started_ts", now_ts))
            if now_ts < started_ts:
                continue
            ref_base = float(grace.get("baseline", baseline_val))
            delta = abs(val - ref_base)
            bound = round(ref_base + delta_limit if val >= ref_base else ref_base - delta_limit, 4)

            if delta >= delta_limit:
                r.set(base_key, json.dumps(base_doc), ex=BASELINE_TTL_SEC)
                elapsed = now_ts - started_ts
                prev_peak = float(grace.get("peak", val))
                if abs(val - ref_base) > abs(prev_peak - ref_base):
                    grace["peak"] = val
                if elapsed >= grace_sec:
                    # Plateau Protection: spike stayed high past lighter-test grace -> FIRE!
                    r.delete(grace_key)
                    r.set(
                        base_key,
                        json.dumps({"val": val, "ts": now_ts, "samples": [[now_ts, val]]}),
                        ex=BASELINE_TTL_SEC,
                    )
                    fire_or_keep_alert(
                        org_id=org_id,
                        slot_id=slot_id,
                        alert_type="VELOCITY_SPIKE",
                        metric_code=metric_code,
                        severity="EMERGENCY",
                        trigger_value=val,
                        threshold_value=bound,
                        message=(
                            f"Sustained velocity emergency on {metric_code} past {grace_sec}s plateau "
                            f"(baseline={ref_base}, peak={grace['peak']}, current={val})"
                        ),
                    )
                    fired.append(metric_code)
                else:
                    r.set(grace_key, json.dumps(grace), ex=max(BASELINE_TTL_SEC, grace_sec + 180))
            else:
                elapsed = now_ts - started_ts
                if delta < (delta_limit * 0.5):
                    # Recovered cleanly before plateau -> absorb lighter-test & audit!
                    r.delete(grace_key)
                    r.set(
                        base_key,
                        json.dumps({"val": val, "ts": now_ts, "samples": [[now_ts, val]]}),
                        ex=BASELINE_TTL_SEC,
                    )
                    with transaction.atomic(), tenant_context(org_id):
                        AccountActivityLog.objects.create(
                            actor=get_system_user(),
                            org_id=org_id,
                            slot_id=slot_id,
                            action="SENSOR_LIVE_TEST_SUPPRESSED",
                            details={
                                "metric": metric_code,
                                "baseline": ref_base,
                                "peak": grace.get("peak"),
                                "recovered": val,
                                "duration_sec": elapsed,
                            },
                        )
                    suppressed.append(metric_code)
                elif elapsed >= grace_sec:
                    # Plateau above 50% delta past grace -> still trigger safety emergency
                    r.delete(grace_key)
                    r.set(
                        base_key,
                        json.dumps({"val": val, "ts": now_ts, "samples": [[now_ts, val]]}),
                        ex=BASELINE_TTL_SEC,
                    )
                    fire_or_keep_alert(
                        org_id=org_id,
                        slot_id=slot_id,
                        alert_type="VELOCITY_SPIKE",
                        metric_code=metric_code,
                        severity="EMERGENCY",
                        trigger_value=val,
                        threshold_value=bound,
                        message=(
                            f"Elevated post-spike {metric_code} plateau past {grace_sec}s "
                            f"(baseline={ref_base}, current={val})"
                        ),
                    )
                    fired.append(metric_code)
                else:
                    # Intermediate delta before grace deadline: keep both baseline and grace alive.
                    r.set(base_key, json.dumps(base_doc), ex=BASELINE_TTL_SEC)
                    r.set(grace_key, json.dumps(grace), ex=max(BASELINE_TTL_SEC, grace_sec + 180))
            continue

        # No active grace: ignore out-of-order historical samples older than latest baseline.
        if base_ts and now_ts < base_ts:
            continue

        raw_samples = base_doc.get("samples")
        window_samples: list[list[float | int]] = []
        if isinstance(raw_samples, list):
            for entry in raw_samples:
                if isinstance(entry, (list, tuple)) and len(entry) == 2:
                    try:
                        s_ts = int(entry[0])
                        s_val = float(entry[1])
                    except (TypeError, ValueError):
                        continue
                    if 0 <= (now_ts - s_ts) <= VELOCITY_WINDOW_SEC:
                        window_samples.append([s_ts, s_val])

        if not window_samples:
            # Gap exceeded VELOCITY_WINDOW_SEC; reset baseline instead of flagging slow drift as a 60s spike.
            r.set(base_key, json.dumps({"val": val, "ts": now_ts, "samples": [[now_ts, val]]}), ex=BASELINE_TTL_SEC)
            continue

        candidates = [s[1] for s in window_samples]
        ref_base = max(candidates, key=lambda c: abs(val - float(c)))
        ref_base = float(ref_base)
        delta = abs(val - ref_base)
        bound = round(ref_base + delta_limit if val >= ref_base else ref_base - delta_limit, 4)

        if delta >= delta_limit:
            # Preserve pre-spike baseline while spike or plateau persists.
            r.set(base_key, json.dumps(base_doc), ex=BASELINE_TTL_SEC)
            grace_doc = {
                "started_ts": now_ts,
                "baseline": ref_base,
                "peak": val,
                "is_live": is_live_frame,
            }
            if grace_sec <= 0:
                r.set(
                    base_key,
                    json.dumps({"val": val, "ts": now_ts, "samples": [[now_ts, val]]}),
                    ex=BASELINE_TTL_SEC,
                )
                fire_or_keep_alert(
                    org_id=org_id,
                    slot_id=slot_id,
                    alert_type="VELOCITY_SPIKE",
                    metric_code=metric_code,
                    severity="EMERGENCY",
                    trigger_value=val,
                    threshold_value=bound,
                    message=(
                        f"Rapid {metric_code} shift detected "
                        f"(baseline={ref_base}, current={val}, delta={round(delta, 2)})"
                    ),
                )
                fired.append(metric_code)
            else:
                r.set(grace_key, json.dumps(grace_doc), ex=max(BASELINE_TTL_SEC, grace_sec + 180))
        else:
            window_samples.append([now_ts, val])
            if len(window_samples) > MAX_WINDOW_SAMPLES:
                window_samples = window_samples[-MAX_WINDOW_SAMPLES:]
            r.set(
                base_key,
                json.dumps({"val": val, "ts": now_ts, "samples": window_samples}),
                ex=BASELINE_TTL_SEC,
            )

    return {"fired": fired, "suppressed": suppressed}
