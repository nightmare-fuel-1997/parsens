"""Stream-draining telemetry consumer — XACK strictly AFTER PostgreSQL commit & alert eval."""

from __future__ import annotations

import json
import logging
import os
import socket
from datetime import datetime, timedelta, timezone as dt_timezone

import redis
from django.db import transaction

from apps.telemetry.models import SensorTelemetry
from parsense.subscriber.dlq import write_dlq
from parsense.subscriber.pipeline import REALTIME_STREAM

logger = logging.getLogger(__name__)

REALTIME_GROUP = "telemetry_consumers"
DEFAULT_BATCH_SIZE = 500
DEFAULT_DLQ_AFTER_DELIVERIES = 5

_redis_client = None


def get_redis_client():
    global _redis_client
    if _redis_client is None:
        url = os.environ.get("REDIS_URL", "redis://:dev_redis_password@localhost:6379")
        _redis_client = redis.Redis.from_url(
            url,
            decode_responses=True,
            socket_connect_timeout=3,
            socket_timeout=5,
        )
    return _redis_client


def set_redis_client(client) -> None:
    global _redis_client
    _redis_client = client


def _config_int(key: str, default: int) -> int:
    try:
        from apps.system_config.models import SystemConfiguration

        raw = (
            SystemConfiguration.objects.filter(key=key)
            .values_list("value", flat=True)
            .first()
        )
        if raw is not None:
            return max(1, int(str(raw).strip()))
    except Exception:
        pass
    return default


def ensure_consumer_group(redis_client) -> None:
    try:
        redis_client.xgroup_create(REALTIME_STREAM, REALTIME_GROUP, id="0", mkstream=True)
    except Exception as exc:
        if "BUSYGROUP" not in str(exc):
            raise


def ingest_stream_entries(entries: list[tuple[str, dict]], *, redis_client=None) -> dict:
    """Persist a batch of Redis stream `(entry_id, fields)` into `sensor_telemetry` and run alerts."""
    if not entries:
        return {"inserted": 0, "acked": 0, "dlq": 0}

    r = redis_client or get_redis_client()
    now = datetime.now(tz=dt_timezone.utc)
    rows: list[SensorTelemetry] = []
    valid_ids: list[str] = []
    eval_items: list[dict] = []
    dlq_count = 0

    for idx, (entry_id, fields) in enumerate(entries):
        try:
            org_id = str(fields["org_id"])
            slot_id = int(fields["slot_id"])
            unit_id = str(fields.get("unit_id") or "")
            ts_int = int(fields["ts"])
            device_ts = datetime.fromtimestamp(ts_int, tz=dt_timezone.utc)
            metrics = json.loads(fields["m"]) if isinstance(fields["m"], str) else dict(fields["m"])
            errs = json.loads(fields.get("err") or "[]") if isinstance(fields.get("err"), str) else list(fields.get("err") or [])
            clock_drift = str(fields.get("clock_drift", "0")) in {"1", "true", "True"}
        except Exception as exc:
            write_dlq(
                r,
                reason=f"stream_decode_error:{exc}",
                topic=REALTIME_STREAM,
                payload_raw=json.dumps(fields, default=str),
            )
            r.xack(REALTIME_STREAM, REALTIME_GROUP, entry_id)
            dlq_count += 1
            continue

        rows.append(
            SensorTelemetry(
                server_received_ts=now + timedelta(microseconds=idx),
                device_ts=device_ts,
                org_id=org_id,
                slot_id=slot_id,
                unit_id=unit_id or None,
                metrics=metrics,
                sensor_errors=errs,
                clock_drift=clock_drift,
            )
        )
        valid_ids.append(entry_id)
        eval_items.append(
            {
                "org_id": org_id,
                "slot_id": slot_id,
                "unit_id": unit_id,
                "ts": ts_int,
                "metrics": metrics,
                "errors": errs,
            }
        )

    inserted = 0
    if rows:
        with transaction.atomic():
            SensorTelemetry.objects.bulk_create(rows)
            inserted = len(rows)

        # Evaluate alerts post-persist (each item wrapped so one alert issue doesn't drop XACK)
        try:
            from apps.alerts.services.evaluation import evaluate_telemetry_batch

            evaluate_telemetry_batch(eval_items, redis_client=r)
        except Exception:
            logger.exception("alert evaluation failed for telemetry batch")

        r.xack(REALTIME_STREAM, REALTIME_GROUP, *valid_ids)

    return {"inserted": inserted, "acked": len(valid_ids) + dlq_count, "dlq": dlq_count}


def drain_realtime_stream(*, redis_client=None, batch_size: int | None = None, consumer_name: str | None = None) -> dict:
    """Read pending & new messages from `telemetry:realtime`, persisting + acking safely."""
    r = redis_client or get_redis_client()
    ensure_consumer_group(r)
    limit = batch_size or _config_int("telemetry_insert_batch_size", DEFAULT_BATCH_SIZE)
    dlq_threshold = _config_int("realtime_dlq_after_deliveries", DEFAULT_DLQ_AFTER_DELIVERIES)
    consumer = consumer_name or f"worker-{socket.gethostname()}-{os.getpid()}"

    # 1. Quarantine any repeat-crashing pending entries (delivery count > threshold)
    try:
        pending = r.xpending_range(REALTIME_STREAM, REALTIME_GROUP, min="-", max="+", count=100)
        for p in pending or []:
            deliveries = int(p.get("times_delivered", 0))
            if deliveries >= dlq_threshold:
                eid = p["message_id"]
                msgs = r.xrange(REALTIME_STREAM, min=eid, max=eid, count=1)
                raw_fields = msgs[0][1] if msgs else {"entry_id": eid}
                write_dlq(
                    r,
                    reason="poison_max_deliveries",
                    topic=REALTIME_STREAM,
                    payload_raw=json.dumps(raw_fields, default=str),
                )
                r.xack(REALTIME_STREAM, REALTIME_GROUP, eid)
    except (AttributeError, NotImplementedError):
        pass

    # 2. Drain unread entries (non-blocking: Celery beat kicks every 2s)
    resp = r.xreadgroup(
        REALTIME_GROUP,
        consumer,
        {REALTIME_STREAM: ">"},
        count=limit,
    )
    entries: list[tuple[str, dict]] = []
    for _stream_name, stream_entries in resp or []:
        entries.extend(stream_entries)

    return ingest_stream_entries(entries, redis_client=r)
