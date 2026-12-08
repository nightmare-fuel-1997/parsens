"""Rollup builders for hourly/daily metric aggregates, alert stats, uptime & org usage."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone as dt_timezone
from decimal import Decimal

from django.db import transaction
from django.db.models import Count
from django.db.models.functions import TruncMinute
from django.utils import timezone

from apps.alerts.models import AlertInstance
from apps.common.jalali import TEHRAN_TZ
from apps.devices.models import SensorSlot
from apps.monitoring.metrics import K_TENANT_COST, _metrics_redis, _safe
from apps.monitoring.models import (
    AlertDailyStat,
    MetricDailyAggregate,
    OrgDailyUsage,
    SlotDailyUptime,
)
from apps.telemetry.models import MetricHourlyAggregate, SensorMetricType, SensorTelemetry
from apps.tenants.context import admin_alias, tenant_context
from apps.tenants.models import Organization


def build_metric_hourly_for_window(bucket_start: datetime | None = None) -> int:
    """Aggregate raw 1-minute `sensor_telemetry` JSONB metrics into `metric_hourly_aggregates`."""
    now = timezone.now()
    if bucket_start is None:
        anchor = now.astimezone(dt_timezone.utc).replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
    else:
        anchor = bucket_start.astimezone(dt_timezone.utc).replace(minute=0, second=0, microsecond=0)
    bucket_end = anchor + timedelta(hours=1)

    alias = admin_alias()
    org_ids = list(Organization.objects.using(alias).values_list("org_id", flat=True))
    if not org_ids:
        return 0

    valid_metrics = set(SensorMetricType.objects.using(alias).values_list("metric_key", flat=True))
    grouped: dict[tuple[str, int, str], list[float]] = {}
    for oid_val in org_ids:
        oid = str(oid_val)
        rows = (
            SensorTelemetry.objects.using(alias)
            .filter(
                org_id=oid_val,
                server_received_ts__gte=anchor,
                server_received_ts__lt=bucket_end,
            )
            .only("org_id", "slot_id", "metrics")
            .iterator(chunk_size=1000)
        )
        for row in rows:
            sid = int(row.slot_id)
            for metric_key, raw_v in (row.metrics or {}).items():
                if valid_metrics and metric_key not in valid_metrics:
                    continue
                if isinstance(raw_v, (int, float)) and not isinstance(raw_v, bool):
                    fval = float(raw_v)
                    if math.isfinite(fval):
                        grouped.setdefault((oid, sid, metric_key), []).append(fval)

    written = 0
    for (oid, sid, metric_key), vals in grouped.items():
        avg_v = sum(vals) / len(vals)
        variance = sum((x - avg_v) ** 2 for x in vals) / len(vals)
        std_v = math.sqrt(variance)
        with tenant_context(oid):
            obj, _ = MetricHourlyAggregate.objects.update_or_create(
                bucket_hr=anchor,
                org_id=oid,
                slot_id=sid,
                metric_id=metric_key,
                defaults={
                    "avg_val": Decimal(str(round(avg_v, 4))),
                    "min_val": Decimal(str(round(min(vals), 4))),
                    "max_val": Decimal(str(round(max(vals), 4))),
                    "stddev_val": Decimal(str(round(std_v, 4))),
                    "sample_count": len(vals),
                },
            )
            _ = obj
            written += 1
    return written


def _tehran_day_bounds(target_day: date | None = None) -> tuple[date, datetime, datetime]:
    """Return `(day, start_dt, end_dt)` aligned to Asia/Tehran midnight."""
    day = (
        target_day
        if target_day is not None
        else (timezone.now().astimezone(TEHRAN_TZ).date() - timedelta(days=1))
    )
    start_dt = datetime(day.year, day.month, day.day, tzinfo=TEHRAN_TZ)
    end_dt = start_dt + timedelta(days=1)
    return day, start_dt, end_dt


def build_metric_daily_for_day(target_day: date | None = None) -> int:
    day, start_dt, end_dt = _tehran_day_bounds(target_day)

    hourlies = list(
        MetricHourlyAggregate.objects.using(admin_alias()).filter(
            bucket_hr__gte=start_dt, bucket_hr__lt=end_dt
        )
    )
    grouped: dict[tuple[str, int, str], list[MetricHourlyAggregate]] = {}
    for h in hourlies:
        grouped.setdefault((str(h.org_id), h.slot_id, h.metric_id), []).append(h)

    written = 0
    for (oid, sid, metric_key), items in grouped.items():
        total_samples = sum(i.sample_count for i in items)
        if total_samples <= 0:
            continue
        weighted_avg = sum(float(i.avg_val or 0) * i.sample_count for i in items) / total_samples
        min_vals = [float(i.min_val) for i in items if i.min_val is not None]
        max_vals = [float(i.max_val) for i in items if i.max_val is not None]
        min_v = min(min_vals) if min_vals else weighted_avg
        max_v = max(max_vals) if max_vals else weighted_avg
        pooled_var = (
            sum(
                i.sample_count
                * (float(i.stddev_val or 0) ** 2 + (float(i.avg_val or 0) - weighted_avg) ** 2)
                for i in items
            )
            / total_samples
        )
        std_avg = math.sqrt(max(0.0, pooled_var))
        with tenant_context(oid):
            MetricDailyAggregate.objects.update_or_create(
                org_id=oid,
                slot_id=sid,
                metric_key=metric_key,
                day=day,
                defaults={
                    "avg_val": Decimal(str(round(weighted_avg, 4))),
                    "min_val": Decimal(str(round(min_v, 4))),
                    "max_val": Decimal(str(round(max_v, 4))),
                    "stddev_val": Decimal(str(round(std_avg, 4))),
                    "sample_count": total_samples,
                },
            )
            written += 1
    return written


def build_alert_stats_for_day(target_day: date | None = None) -> int:
    day, start_dt, end_dt = _tehran_day_bounds(target_day)

    alerts = list(
        AlertInstance.objects.using(admin_alias()).filter(
            triggered_at__gte=start_dt, triggered_at__lt=end_dt
        )
    )
    grouped: dict[tuple[str, int], list[AlertInstance]] = {}
    for a in alerts:
        grouped.setdefault((str(a.org_id), a.slot_id), []).append(a)

    written = 0
    for (oid, sid), items in grouped.items():
        ack_secs = [
            int((a.acknowledged_at - a.triggered_at).total_seconds())
            for a in items
            if a.acknowledged_at is not None
        ]
        max_tier = max(
            3 if a.escalated_tier3_at else (2 if a.escalated_tier2_at else 1)
            for a in items
        )
        with tenant_context(oid):
            AlertDailyStat.objects.update_or_create(
                org_id=oid,
                slot_id=sid,
                day=day,
                defaults={
                    "total_alerts": len(items),
                    "resolved_alerts": sum(1 for a in items if a.status == "RESOLVED"),
                    "avg_ack_seconds": int(sum(ack_secs) / len(ack_secs)) if ack_secs else None,
                    "max_tier": max_tier,
                },
            )
            written += 1
    return written


def build_slot_uptime_for_day(target_day: date | None = None) -> int:
    day, start_dt, end_dt = _tehran_day_bounds(target_day)

    alias = admin_alias()
    slots = list(
        SensorSlot.objects.using(alias)
        .filter(provisioning_status="PROVISIONED")
        .values("id", "org_id", "report_interval_sec")
    )
    if not slots:
        return 0
    org_ids = list({s["org_id"] for s in slots})
    counts_qs = (
        SensorTelemetry.objects.using(alias)
        .filter(org_id__in=org_ids, server_received_ts__gte=start_dt, server_received_ts__lt=end_dt)
        .values("org_id", "slot_id")
        .annotate(received_minutes=Count(TruncMinute("device_ts"), distinct=True))
    )
    mins_by_slot = {
        (str(r["org_id"]), int(r["slot_id"])): int(r["received_minutes"] or 0)
        for r in counts_qs
    }

    written = 0
    for s in slots:
        oid = str(s["org_id"])
        sid = int(s["id"])
        interval = max(15, int(s.get("report_interval_sec") or 60))
        expected = max(1, min(1440, 86400 // interval))
        received = min(expected, mins_by_slot.get((oid, sid), 0))
        pct = Decimal(str(round((received / float(expected)) * 100.0, 2)))
        with tenant_context(oid):
            SlotDailyUptime.objects.update_or_create(
                org_id=oid,
                slot_id=sid,
                day=day,
                defaults={
                    "expected_minutes": expected,
                    "received_minutes": received,
                    "uptime_pct": pct,
                },
            )
            written += 1
    return written


def build_org_usage_for_day(target_day: date | None = None) -> int:
    day, start_dt, end_dt = _tehran_day_bounds(target_day)

    alias = admin_alias()
    orgs = list(Organization.objects.using(alias).values_list("org_id", flat=True))
    redis_client = _safe(_metrics_redis)
    written = 0

    for oid in orgs:
        oid_str = str(oid)
        with transaction.atomic(), tenant_context(oid_str):
            active_slots = SensorSlot.objects.filter(
                org_id=oid_str, provisioning_status="PROVISIONED"
            ).count()
            msgs = SensorTelemetry.objects.filter(
                org_id=oid_str, server_received_ts__gte=start_dt, server_received_ts__lt=end_dt
            ).count()
            alerts = AlertInstance.objects.filter(
                org_id=oid_str, triggered_at__gte=start_dt, triggered_at__lt=end_dt
            ).count()
            est_cost = round(active_slots * 0.25 + msgs * 0.00001, 4)
            OrgDailyUsage.objects.update_or_create(
                org_id=oid_str,
                day=day,
                defaults={
                    "active_slots": active_slots,
                    "telemetry_messages": msgs,
                    "alerts_fired": alerts,
                    "estimated_cost_usd": Decimal(str(est_cost)),
                },
            )
        if redis_client is not None:
            _safe(redis_client.set, K_TENANT_COST.format(org=oid_str), repr(est_cost), ex=7 * 86400)
        written += 1
    return written
