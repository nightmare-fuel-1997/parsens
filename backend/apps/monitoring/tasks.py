"""Celery beat tasks for metric rollups, org daily usage & heartbeat."""

from __future__ import annotations

from celery import shared_task

from apps.monitoring.metrics import note_beat_heartbeat
from apps.monitoring.services_aggregates import (
    build_alert_stats_for_day,
    build_metric_daily_for_day,
    build_metric_hourly_for_window,
    build_org_usage_for_day,
    build_slot_uptime_for_day,
)


@shared_task(name="monitoring.beat_heartbeat")
def beat_heartbeat() -> dict:
    note_beat_heartbeat()
    return {"ok": True}


@shared_task(name="aggregates.build_metric_hourly")
def build_metric_hourly() -> dict:
    return {"written": build_metric_hourly_for_window()}


@shared_task(name="aggregates.build_metric_daily")
def build_metric_daily() -> dict:
    return {"written": build_metric_daily_for_day()}


@shared_task(name="aggregates.build_alert_stats")
def build_alert_stats() -> dict:
    return {"written": build_alert_stats_for_day()}


@shared_task(name="aggregates.build_slot_uptime")
def build_slot_uptime() -> dict:
    return {"written": build_slot_uptime_for_day()}


@shared_task(name="monitoring.build_org_usage")
def build_org_usage() -> dict:
    return {"written": build_org_usage_for_day()}
