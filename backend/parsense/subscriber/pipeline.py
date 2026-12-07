"""Option A+1 binding resolution, clock-drift guard, pressure auto-discovery,
Lua atomic stream ingestion, and Live Auto-RoC fast-path processing.
"""

from __future__ import annotations

import json
import logging
import math
import random
import time
from uuid import UUID

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction

from apps.accounts.system import get_system_user
from apps.auditing.models import AccountActivityLog
from apps.devices.models import SensorSlot
from parsense.subscriber.dlq import write_dlq
from apps.tenants.context import tenant_context

logger = logging.getLogger(__name__)

REALTIME_STREAM = "telemetry:realtime"
REALTIME_STREAM_MAXLEN = 200000
ALLOWED_LIVE_STATES = frozenset({"STARTED", "ACTIVE", "SETTLING", "ENDED"})
KNOWN_METRICS = frozenset({"temp", "humidity", "pressure"})

BIND_CACHE_TTL_BASE = 300
NEG_CACHE_TTL = 30
AUTODISCOVER_WINDOW_TTL = 3600

LUA_ATOMIC_TELEMETRY = """
local dedup_key = KEYS[1]
local last_seen_key = KEYS[2]
local unit_status_key = KEYS[3]
local stream_key = KEYS[4]

local dedup_ttl = tonumber(ARGV[1])
local now_ts = ARGV[2]
local org_id = ARGV[3]
local slot_id = ARGV[4]
local unit_id = ARGV[5]
local ts = ARGV[6]
local metrics_json = ARGV[7]
local err_json = ARGV[8]
local clock_drift = ARGV[9]
local max_len = ARGV[10]

if redis.call('EXISTS', dedup_key) == 1 then
  return {'DUPLICATE', ''}
end

redis.call('SET', dedup_key, '1', 'EX', dedup_ttl)
redis.call('SET', last_seen_key, now_ts)
redis.call('HSET', unit_status_key, 'state', 'ONLINE', 'last_seen', now_ts, 'slot_id', slot_id)
local entry_id = redis.call(
  'XADD', stream_key, 'MAXLEN', '~', max_len, '*',
  'org_id', org_id,
  'slot_id', slot_id,
  'unit_id', unit_id,
  'ts', ts,
  'm', metrics_json,
  'err', err_json,
  'clock_drift', clock_drift
)
return {'OK', entry_id}
"""


def _config_int(key: str, default: int) -> int:
    try:
        from apps.system_config.models import SystemConfiguration

        raw = (
            SystemConfiguration.objects.filter(key=key)
            .values_list("value", flat=True)
            .first()
        )
        if raw is not None:
            return int(str(raw).strip())
    except Exception:
        pass
    return default


def resolve_slot_binding(redis_client, org_id: str, unit_id: str) -> dict | None:
    """Option A+1 tenant-isolated SensorSlot binding lookup with positive & negative caching."""
    try:
        org_uuid = str(UUID(str(org_id)))
    except (ValueError, TypeError):
        return None

    neg_key = f"unit:neg:{org_uuid}:{unit_id}"
    if redis_client.get(neg_key):
        return None

    bind_key = f"unit:bind:{org_uuid}:{unit_id}"
    cached = redis_client.get(bind_key)
    if cached:
        try:
            data = json.loads(cached)
            if data.get("status") == "PROVISIONED":
                return data
            return None
        except (TypeError, ValueError):
            pass

    with transaction.atomic(), tenant_context(org_uuid):
        slot = (
            SensorSlot.objects.filter(org_id=org_uuid, active_unit_id=unit_id)
            .values("id", "provisioning_status", "supported_metrics")
            .first()
        )
    if slot is None or slot["provisioning_status"] != "PROVISIONED":
        redis_client.set(neg_key, "1", ex=NEG_CACHE_TTL)
        return None

    doc = {
        "slot_id": int(slot["id"]),
        "status": slot["provisioning_status"],
        "supported_metrics": list(slot["supported_metrics"] or ["temp", "humidity"]),
    }
    ttl = BIND_CACHE_TTL_BASE + random.randint(0, 30)
    redis_client.set(bind_key, json.dumps(doc), ex=ttl)
    return doc


def apply_clock_drift_guard(
    device_ts, server_now_ts: int, max_skew_sec: int | None = None
) -> tuple[int, bool]:
    """Clamp device timestamp to `server_now_ts` if skew exceeds `clock_drift_max_skew_sec`."""
    skew_limit = (
        max_skew_sec
        if max_skew_sec is not None
        else _config_int("clock_drift_max_skew_sec", 600)
    )
    if isinstance(device_ts, bool) or device_ts is None:
        return server_now_ts, True
    try:
        fval = float(device_ts)
        if not math.isfinite(fval):
            return server_now_ts, True
        ts_int = int(fval)
    except (TypeError, ValueError, OverflowError):
        return server_now_ts, True

    if abs(ts_int - server_now_ts) > skew_limit:
        return server_now_ts, True
    return ts_int, False


def parse_metrics_map(raw_m, raw_err=None) -> tuple[dict[str, float], list[str]] | None:
    """Validate compact flat map `m` (`temp`, `humidity`, optional `pressure`) and `err`."""
    if not isinstance(raw_m, dict):
        return None
    cleaned: dict[str, float] = {}
    for k, v in raw_m.items():
        if k not in KNOWN_METRICS:
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            continue
        fval = float(v)
        if not math.isfinite(fval):
            continue
        if k == "humidity" and not (0.0 <= fval <= 100.0):
            continue
        if k == "temp" and not (-60.0 <= fval <= 150.0):
            continue
        if k == "pressure" and not (300.0 <= fval <= 1200.0):
            continue
        cleaned[k] = round(fval, 4)

    errs: list[str] = []
    if isinstance(raw_err, list):
        errs = [str(e) for e in raw_err if str(e) in KNOWN_METRICS]

    if not cleaned and not errs:
        return None
    return cleaned, errs


def maybe_autodiscover_pressure(
    redis_client,
    *,
    org_id: str,
    slot_id: int,
    unit_id: str,
    metrics: dict[str, float],
    binding: dict,
    min_windows: int | None = None,
) -> bool:
    """Enable `pressure` on a SensorSlot after `min_windows` valid readings."""
    if "pressure" not in metrics:
        return False
    supported = list(binding.get("supported_metrics") or ["temp", "humidity"])
    if "pressure" in supported:
        return False

    required = (
        min_windows
        if min_windows is not None
        else _config_int("metric_autodiscover_min_windows", 3)
    )
    counter_key = f"autodiscover:{slot_id}:pressure"
    count = int(redis_client.incr(counter_key))
    if count == 1:
        redis_client.expire(counter_key, AUTODISCOVER_WINDOW_TTL)
    if count < required:
        return False

    with transaction.atomic(), tenant_context(org_id):
        slot = SensorSlot.objects.select_for_update().filter(org_id=org_id, pk=slot_id).first()
        if slot is None:
            return False
        cur = list(slot.supported_metrics or ["temp", "humidity"])
        if "pressure" not in cur:
            cur.append("pressure")
            slot.supported_metrics = cur
            slot.save(update_fields=["supported_metrics"])
            AccountActivityLog.objects.create(
                actor=get_system_user(),
                org_id=org_id,
                group_id=slot.group_id,
                slot=slot,
                action="METRIC_AUTODISCOVERED",
                details={"metric": "pressure", "windows": count, "unit_id": unit_id},
            )
            binding["supported_metrics"] = cur

    bind_key = f"unit:bind:{org_id}:{unit_id}"
    ttl = BIND_CACHE_TTL_BASE + random.randint(0, 30)
    redis_client.set(bind_key, json.dumps(binding), ex=ttl)
    return True


def _run_atomic_telemetry(
    redis_client,
    *,
    dedup_key: str,
    last_seen_key: str,
    unit_status_key: str,
    dedup_ttl: int,
    now_ts: int,
    org_id: str,
    slot_id: int,
    unit_id: str,
    effective_ts: int,
    metrics: dict,
    errs: list[str],
    clock_drift: bool,
) -> tuple[str, str]:
    metrics_json = json.dumps(metrics, separators=(",", ":"))
    err_json = json.dumps(errs, separators=(",", ":"))
    drift_flag = "1" if clock_drift else "0"

    try:
        res = redis_client.eval(
            LUA_ATOMIC_TELEMETRY,
            4,
            dedup_key,
            last_seen_key,
            unit_status_key,
            REALTIME_STREAM,
            str(dedup_ttl),
            str(now_ts),
            str(org_id),
            str(slot_id),
            str(unit_id),
            str(effective_ts),
            metrics_json,
            err_json,
            drift_flag,
            str(REALTIME_STREAM_MAXLEN),
        )
        return str(res[0]), str(res[1])
    except (AttributeError, NotImplementedError):
        # Pure-Python fallback for simple test doubles lacking Lua eval
        if redis_client.get(dedup_key):
            return "DUPLICATE", ""
        redis_client.set(dedup_key, "1", ex=dedup_ttl)
        redis_client.set(last_seen_key, str(now_ts))
        redis_client.hset(
            unit_status_key,
            mapping={"state": "ONLINE", "last_seen": str(now_ts), "slot_id": str(slot_id)},
        )
        entry_id = redis_client.xadd(
            REALTIME_STREAM,
            {
                "org_id": str(org_id),
                "slot_id": str(slot_id),
                "unit_id": str(unit_id),
                "ts": str(effective_ts),
                "m": metrics_json,
                "err": err_json,
                "clock_drift": drift_flag,
            },
            maxlen=REALTIME_STREAM_MAXLEN,
            approximate=True,
        )
        return "OK", str(entry_id)


def _rollback_atomic_telemetry(redis_client, dedup_key: str, entry_id: str) -> None:
    try:
        redis_client.delete(dedup_key)
        if entry_id:
            redis_client.xdel(REALTIME_STREAM, entry_id)
    except Exception:
        logger.exception("failed compensating rollback for dedup_key=%s", dedup_key)


def _push_ws_frame(org_id: str, slot_id: int, event_type: str, payload: dict) -> None:
    try:
        channel_layer = get_channel_layer()
        if channel_layer is None:
            return
        async_to_sync(channel_layer.group_send)(
            f"telemetry_{org_id}_{slot_id}",
            {"type": event_type, "payload": payload},
        )
    except Exception:
        logger.debug("WS push skipped/failed for slot=%s", slot_id, exc_info=True)


def process_telemetry_message(
    redis_client,
    *,
    org_id: str,
    unit_id: str,
    topic: str,
    raw_payload: bytes,
    now_ts: int | None = None,
) -> str:
    """Validate, resolve Option A+1 binding, guard clock drift, auto-discover pressure,
    and atomically persist 1-minute telemetry to `telemetry:realtime`.
    """
    server_now = int(now_ts if now_ts is not None else time.time())
    try:
        payload = json.loads(raw_payload.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        write_dlq(redis_client, reason="invalid_json", topic=topic, payload_raw=raw_payload, org_id=org_id, unit_id=unit_id)
        return "DLQ"

    if not isinstance(payload, dict) or isinstance(payload.get("v"), bool) or payload.get("v") != 1:
        write_dlq(redis_client, reason="invalid_schema_version", topic=topic, payload_raw=raw_payload, org_id=org_id, unit_id=unit_id)
        return "DLQ"

    binding = resolve_slot_binding(redis_client, org_id, unit_id)
    if binding is None:
        write_dlq(redis_client, reason="unprovisioned_or_unbound_unit", topic=topic, payload_raw=raw_payload, org_id=org_id, unit_id=unit_id)
        return "DLQ"

    parsed = parse_metrics_map(payload.get("m"), payload.get("err"))
    if parsed is None:
        write_dlq(redis_client, reason="empty_or_invalid_metrics", topic=topic, payload_raw=raw_payload, org_id=org_id, unit_id=unit_id)
        return "DLQ"

    metrics, errs = parsed
    slot_id = int(binding["slot_id"])
    effective_ts, clock_drift = apply_clock_drift_guard(payload.get("ts"), server_now)

    maybe_autodiscover_pressure(
        redis_client,
        org_id=org_id,
        slot_id=slot_id,
        unit_id=unit_id,
        metrics=metrics,
        binding=binding,
    )

    dedup_ttl = _config_int("dedup_window_sec", 90000)
    dedup_key = f"dedup:{org_id}:{slot_id}:{effective_ts}:t"
    last_seen_key = f"slot:last_seen:{slot_id}"
    unit_status_key = f"unit:status:{unit_id}"

    status, entry_id = _run_atomic_telemetry(
        redis_client,
        dedup_key=dedup_key,
        last_seen_key=last_seen_key,
        unit_status_key=unit_status_key,
        dedup_ttl=dedup_ttl,
        now_ts=server_now,
        org_id=org_id,
        slot_id=slot_id,
        unit_id=unit_id,
        effective_ts=effective_ts,
        metrics=metrics,
        errs=errs,
        clock_drift=clock_drift,
    )
    if status == "DUPLICATE":
        return "DUPLICATE"

    try:
        _push_ws_frame(
            org_id,
            slot_id,
            "telemetry.reading",
            {
                "kind": "telemetry",
                "slot_id": slot_id,
                "unit_id": unit_id,
                "ts": effective_ts,
                "clock_drift": clock_drift,
                "metrics": metrics,
                "err": errs,
            },
        )
    except Exception:
        _rollback_atomic_telemetry(redis_client, dedup_key, entry_id)
        raise

    return "OK"


def process_live_message(
    redis_client,
    *,
    org_id: str,
    unit_id: str,
    topic: str,
    raw_payload: bytes,
    now_ts: int | None = None,
) -> str:
    """Fast-path processing for `Auto-RoC` burst frames (`{org}/p/{uid}/live`)."""
    server_now = int(now_ts if now_ts is not None else time.time())
    try:
        payload = json.loads(raw_payload.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        write_dlq(redis_client, reason="invalid_json", topic=topic, payload_raw=raw_payload, org_id=org_id, unit_id=unit_id)
        return "DLQ"

    st = str(payload.get("st") or "").upper() if isinstance(payload, dict) else ""
    if (
        not isinstance(payload, dict)
        or isinstance(payload.get("v"), bool)
        or payload.get("v") != 1
        or st not in ALLOWED_LIVE_STATES
    ):
        write_dlq(redis_client, reason="invalid_live_frame", topic=topic, payload_raw=raw_payload, org_id=org_id, unit_id=unit_id)
        return "DLQ"

    binding = resolve_slot_binding(redis_client, org_id, unit_id)
    if binding is None:
        write_dlq(redis_client, reason="unprovisioned_or_unbound_unit", topic=topic, payload_raw=raw_payload, org_id=org_id, unit_id=unit_id)
        return "DLQ"

    parsed = parse_metrics_map(payload.get("m"), payload.get("err"))
    if parsed is None:
        write_dlq(redis_client, reason="empty_or_invalid_metrics", topic=topic, payload_raw=raw_payload, org_id=org_id, unit_id=unit_id)
        return "DLQ"

    metrics, errs = parsed
    slot_id = int(binding["slot_id"])
    effective_ts, clock_drift = apply_clock_drift_guard(payload.get("ts"), server_now)

    live_key = f"live:session:{slot_id}"
    end_reason = str(payload.get("r") or "").strip().lower() or None
    session_doc = {
        "st": st,
        "sid": str(payload.get("sid") or ""),
        "trig": str(payload.get("trig") or ""),
        "d": payload.get("d"),
        "w": payload.get("w"),
        "ts": effective_ts,
        "metrics": metrics,
    }
    if end_reason is not None:
        session_doc["r"] = end_reason
    if st == "ENDED":
        redis_client.delete(live_key)
    else:
        redis_client.set(live_key, json.dumps(session_doc), ex=240)

    redis_client.set(f"slot:last_seen:{slot_id}", str(server_now))
    redis_client.hset(
        f"unit:status:{unit_id}",
        mapping={"state": "ONLINE", "last_seen": str(server_now), "slot_id": str(slot_id)},
    )

    frame = {
        "kind": "live",
        "slot_id": slot_id,
        "unit_id": unit_id,
        "ts": effective_ts,
        "clock_drift": clock_drift,
        **session_doc,
        "err": errs,
    }
    _push_ws_frame(org_id, slot_id, "telemetry.live", frame)

    # Evaluate live velocity & 60s lighter-test smart grace immediately
    try:
        from apps.alerts.services.velocity import evaluate_velocity_for_metrics

        evaluate_velocity_for_metrics(
            org_id=org_id,
            slot_id=slot_id,
            metrics=metrics,
            ts=effective_ts,
            is_live_frame=True,
            supported_metrics=binding.get("supported_metrics"),
            redis_client=redis_client,
        )
    except Exception:
        logger.exception("live velocity evaluation failed")

    if st == "ENDED":
        try:
            from apps.alerts.services.live_lockout import handle_live_session_ended

            handle_live_session_ended(
                org_id=org_id,
                slot_id=slot_id,
                reason=end_reason,
                sid=session_doc["sid"],
                trig=session_doc["trig"],
                redis_client=redis_client,
            )
        except Exception:
            logger.exception("live lockout evaluation failed")

    return "OK"
