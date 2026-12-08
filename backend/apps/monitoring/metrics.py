"""Prometheus collectors & Redis multi-process bridge for Parsense."""

from __future__ import annotations

import os
import threading
import time

from prometheus_client import Counter, Gauge, Histogram

TELEMETRY_INGESTED = Counter(
    "telemetry_ingested_total",
    "Total telemetry messages ingested",
    ["org_id", "slot_id"],
)
ALERTS_CREATED = Counter("alerts_created_total", "Alerts created", ["tier", "metric_type"])
ALERTS_RESOLVED = Counter("alerts_resolved_total", "Alerts resolved", ["tier"])
INGESTION_LATENCY = Histogram(
    "telemetry_ingestion_latency_seconds",
    "End-to-end ingestion latency",
    buckets=[0.01, 0.05, 0.1, 0.25, 0.5, 1, 2],
)
DB_CONNECTIONS = Gauge("db_connections_active", "Active PostgreSQL connections")
REDIS_QUEUE_DEPTH = Gauge("redis_queue_depth", "Telemetry stream queue depth", ["queue"])
WS_CONNECTIONS = Gauge("websocket_active_connections", "Active WebSocket connections")
ALERT_EVAL_LATENCY = Histogram(
    "alert_eval_latency_seconds",
    "Inline threshold & velocity evaluation latency",
    buckets=[0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5],
)
TELEMETRY_DLQ_DEPTH = Gauge(
    "telemetry_dead_letter_depth", "XLEN of telemetry:dead_letter stream"
)
CELERY_QUEUE_DEPTH = Gauge("celery_queue_depth", "Celery broker queue depth", ["queue"])
BEAT_HEARTBEAT_TS = Gauge(
    "celery_beat_heartbeat_timestamp_seconds", "Last beat heartbeat (unix ts)"
)
TENANT_COST_ESTIMATE_USD = Gauge(
    "tenant_cost_estimate_usd", "Estimated daily cost per tenant (USD)", ["org_id"]
)

K_INGESTED = "metrics:ingested:{org}:{slot}"
K_ALERTS_CREATED = "metrics:alerts_created:{tier}:{metric_type}"
K_ALERTS_RESOLVED = "metrics:alerts_resolved:{tier}"
K_INGEST_LATENCY_RING = "metrics:ingest_latency_ring"
K_EVAL_LATENCY_RING = "metrics:alert_eval_latency_ring"
K_BEAT_TS = "metrics:beat_heartbeat_ts"
K_TENANT_COST = "metrics:tenant_cost:{org}"
_LATENCY_RING_MAX = 2000


_METRICS_REDIS_LOCK = threading.Lock()
_METRICS_REDIS_CLIENTS: dict[str, object] = {}


def _metrics_redis():
    import redis

    url = os.environ.get("REDIS_URL", "redis://:dev_redis_password@localhost:6379")
    with _METRICS_REDIS_LOCK:
        client = _METRICS_REDIS_CLIENTS.get(url)
        if client is None:
            client = redis.Redis.from_url(
                url,
                decode_responses=True,
                socket_connect_timeout=0.6,
                socket_timeout=0.6,
            )
            _METRICS_REDIS_CLIENTS[url] = client
        return client


def _safe(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception:
        return None


def bump_ingested(org_id: str, slot_id: int | str, count: int = 1, *, client=None) -> None:
    c = client or _safe(_metrics_redis)
    if c is not None:
        key = K_INGESTED.format(org=org_id, slot=slot_id)
        _safe(c.incrby, key, count)
        _safe(c.expire, key, 7 * 86400)


def bump_alert_created(tier: str, metric_type: str, count: int = 1, *, client=None) -> None:
    c = client or _safe(_metrics_redis)
    if c is not None:
        _safe(c.incrby, K_ALERTS_CREATED.format(tier=tier, metric_type=metric_type), count)


def bump_alert_resolved(tier: str, count: int = 1, *, client=None) -> None:
    c = client or _safe(_metrics_redis)
    if c is not None:
        _safe(c.incrby, K_ALERTS_RESOLVED.format(tier=tier), count)


def observe_ingestion_latency(seconds: float, *, client=None) -> None:
    c = client or _safe(_metrics_redis)
    if c is not None:
        _safe(c.rpush, K_INGEST_LATENCY_RING, repr(seconds))
        _safe(c.ltrim, K_INGEST_LATENCY_RING, -_LATENCY_RING_MAX, -1)


def observe_alert_eval_latency(seconds: float, *, client=None) -> None:
    c = client or _safe(_metrics_redis)
    if c is not None:
        _safe(c.rpush, K_EVAL_LATENCY_RING, repr(seconds))
        _safe(c.ltrim, K_EVAL_LATENCY_RING, -_LATENCY_RING_MAX, -1)


def note_beat_heartbeat(client=None) -> None:
    c = client or _safe(_metrics_redis)
    if c is not None:
        _safe(c.set, K_BEAT_TS, repr(time.time()))


def _mget_map(client, keys: list[str], chunk_size: int = 200) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    mget_fn = getattr(client, "mget", None)
    for i in range(0, len(keys), chunk_size):
        chunk = keys[i : i + chunk_size]
        if callable(mget_fn):
            vals = mget_fn(chunk)
            for k, v in zip(chunk, vals):
                out[k] = v
        else:
            for k in chunk:
                out[k] = client.get(k)
    return out


def _refresh_counters(client) -> None:
    ing_keys = list(client.scan_iter("metrics:ingested:*"))
    ing_vals = _mget_map(client, ing_keys)
    for key in ing_keys:
        try:
            _, _, rest = key.split(":", 2)
            org_id, slot_id = rest.rsplit(":", 1)
        except ValueError:
            continue
        TELEMETRY_INGESTED.labels(org_id=org_id, slot_id=slot_id)._value.set(
            int(ing_vals.get(key) or 0)
        )
    created_keys = list(client.scan_iter("metrics:alerts_created:*"))
    created_vals = _mget_map(client, created_keys)
    for key in created_keys:
        try:
            _, _, tier, metric_type = key.split(":", 3)
        except ValueError:
            continue
        ALERTS_CREATED.labels(tier=tier, metric_type=metric_type)._value.set(
            int(created_vals.get(key) or 0)
        )
    resolved_keys = list(client.scan_iter("metrics:alerts_resolved:*"))
    resolved_vals = _mget_map(client, resolved_keys)
    for key in resolved_keys:
        try:
            _, _, tier = key.split(":", 2)
        except ValueError:
            continue
        ALERTS_RESOLVED.labels(tier=tier)._value.set(int(resolved_vals.get(key) or 0))


def _refresh_rings(client) -> None:
    for ring, histogram in (
        (K_INGEST_LATENCY_RING, INGESTION_LATENCY),
        (K_EVAL_LATENCY_RING, ALERT_EVAL_LATENCY),
    ):
        try:
            lrange_fn = getattr(client, "lrange", None)
            ltrim_fn = getattr(client, "ltrim", None)
            if callable(lrange_fn) and callable(ltrim_fn):
                items = lrange_fn(ring, 0, _LATENCY_RING_MAX - 1) or []
                if items:
                    ltrim_fn(ring, len(items), -1)
                    for item in items:
                        histogram.observe(float(item))
            else:
                for _ in range(_LATENCY_RING_MAX):
                    item = client.lpop(ring)
                    if item is None:
                        break
                    histogram.observe(float(item))
        except Exception:
            pass


def _refresh_gauges(client) -> None:
    from django.db import connection

    if connection.vendor == "postgresql":
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT count(*) FROM pg_stat_activity "
                    "WHERE datname = current_database() AND pid <> pg_backend_pid()"
                )
                DB_CONNECTIONS.set(int(cursor.fetchone()[0]))
        except Exception:
            pass

    for label, stream in (("realtime", "telemetry:realtime"), ("dead_letter", "telemetry:dead_letter")):
        try:
            depth = client.xlen(stream)
        except Exception:
            continue
        if label == "realtime":
            REDIS_QUEUE_DEPTH.labels(queue=label).set(depth)
        else:
            TELEMETRY_DLQ_DEPTH.set(depth)

    try:
        ws_keys = list(client.scan_iter("ws:conn:*"))
        ws_vals = _mget_map(client, ws_keys)
        ws_total = sum(max(0, int(ws_vals.get(k) or 0)) for k in ws_keys)
        WS_CONNECTIONS.set(ws_total)
    except Exception:
        pass

    for queue in ("celery", "telemetry_realtime", "alerts", "audit", "provisioning", "notifications"):
        try:
            CELERY_QUEUE_DEPTH.labels(queue=queue).set(client.llen(queue))
        except Exception:
            pass

    try:
        raw = client.get(K_BEAT_TS)
        if raw is not None:
            BEAT_HEARTBEAT_TS.set(float(raw))
    except Exception:
        pass

    try:
        cost_keys = list(client.scan_iter("metrics:tenant_cost:*"))
        cost_vals = _mget_map(client, cost_keys)
        for key in cost_keys:
            org_id = key.split(":", 2)[2]
            raw = cost_vals.get(key)
            if raw is not None:
                TENANT_COST_ESTIMATE_USD.labels(org_id=org_id).set(float(raw))
    except Exception:
        pass


def refresh_gauges() -> None:
    try:
        client = _metrics_redis()
        _refresh_counters(client)
        _refresh_rings(client)
        _refresh_gauges(client)
    except Exception:
        pass
