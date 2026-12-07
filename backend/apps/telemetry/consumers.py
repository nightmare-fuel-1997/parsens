"""Stream-draining telemetry consumer — XACK strictly AFTER PostgreSQL commit & alert eval."""

from __future__ import annotations

import json
import logging
import os
import socket
import time
from datetime import datetime, timedelta, timezone as dt_timezone

import redis
from django.db import IntegrityError, transaction

from apps.monitoring.metrics import bump_ingested, observe_ingestion_latency
from apps.telemetry.models import SensorTelemetry
from parsense.subscriber.dlq import write_dlq
from parsense.subscriber.pipeline import REALTIME_STREAM

logger = logging.getLogger(__name__)

REALTIME_GROUP = "telemetry_consumers"
DEFAULT_BATCH_SIZE = 500
DEFAULT_DLQ_AFTER_DELIVERIES = 5
DEFAULT_PEL_RECLAIM_IDLE_MS = 60_000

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
    from apps.system_config.services import get_config_int

    return get_config_int(key, default, minimum=1)


def ensure_consumer_group(redis_client) -> None:
    try:
        redis_client.xgroup_create(REALTIME_STREAM, REALTIME_GROUP, id="0", mkstream=True)
    except Exception as exc:
        if "BUSYGROUP" not in str(exc):
            raise


def _ack_and_delete(r, *ids: str) -> None:
    if not ids:
        return
    r.xack(REALTIME_STREAM, REALTIME_GROUP, *ids)
    try:
        r.xdel(REALTIME_STREAM, *ids)
    except (AttributeError, NotImplementedError):
        pass


def ingest_stream_entries(entries: list[tuple[str, dict]], *, redis_client=None) -> dict:
    """Persist a batch of Redis stream `(entry_id, fields)` into `sensor_telemetry` and run alerts."""
    if not entries:
        return {"inserted": 0, "acked": 0, "dlq": 0}

    batch_t0 = time.monotonic()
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
            _ack_and_delete(r, entry_id)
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
    saved_ids: list[str] = []
    saved_eval_items: list[dict] = []
    if rows:
        try:
            with transaction.atomic():
                SensorTelemetry.objects.bulk_create(rows)
                inserted = len(rows)
                saved_ids = valid_ids
                saved_eval_items = eval_items
        except IntegrityError:
            for row, eid, item in zip(rows, valid_ids, eval_items):
                try:
                    with transaction.atomic():
                        row.save(force_insert=True)
                    inserted += 1
                    saved_ids.append(eid)
                    saved_eval_items.append(item)
                except IntegrityError as exc:
                    write_dlq(
                        r,
                        reason=f"db_integrity_error:{exc}",
                        topic=REALTIME_STREAM,
                        payload_raw=json.dumps(item, default=str),
                        org_id=item["org_id"],
                        unit_id=item["unit_id"],
                    )
                    _ack_and_delete(r, eid)
                    dlq_count += 1

        if saved_eval_items:
            counts_by_slot: dict[tuple[str, int], int] = {}
            for item in saved_eval_items:
                k = (item["org_id"], item["slot_id"])
                counts_by_slot[k] = counts_by_slot.get(k, 0) + 1
            for (item_org_id, item_slot_id), cnt in counts_by_slot.items():
                bump_ingested(item_org_id, item_slot_id, cnt, client=r)
            observe_ingestion_latency(max(0.0, time.monotonic() - batch_t0), client=r)

            # Evaluate alerts post-persist (each item wrapped so one alert issue doesn't drop XACK)
            try:
                from apps.alerts.services.evaluation import evaluate_telemetry_batch

                evaluate_telemetry_batch(saved_eval_items, redis_client=r)
            except Exception:
                logger.exception("alert evaluation failed for telemetry batch")

        if saved_ids:
            _ack_and_delete(r, *saved_ids)

    return {"inserted": inserted, "acked": len(saved_ids) + dlq_count, "dlq": dlq_count}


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
                _ack_and_delete(r, eid)
    except (AttributeError, NotImplementedError):
        pass

    # 2. Reclaim stuck PEL entries left behind by crashed/killed workers
    reclaimed: list[tuple[str, dict]] = []
    if hasattr(r, "xautoclaim"):
        try:
            res = r.xautoclaim(
                REALTIME_STREAM,
                REALTIME_GROUP,
                consumer,
                min_idle_time=DEFAULT_PEL_RECLAIM_IDLE_MS,
                start_id="0-0",
                count=min(limit, 100),
            )
            if isinstance(res, (list, tuple)) and len(res) >= 2 and res[1]:
                reclaimed = [(eid, f) for eid, f in res[1] if f]
        except (AttributeError, NotImplementedError):
            pass

    # 3. Drain unread entries (non-blocking: Celery beat kicks every 2s)
    entries: list[tuple[str, dict]] = list(reclaimed)
    new_limit = max(0, limit - len(reclaimed))
    if new_limit > 0:
        resp = r.xreadgroup(
            REALTIME_GROUP,
            consumer,
            {REALTIME_STREAM: ">"},
            count=new_limit,
        )
        for _stream_name, stream_entries in resp or []:
            entries.extend(stream_entries)

    return ingest_stream_entries(entries, redis_client=r)
