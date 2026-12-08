"""Celery beat tasks for metric rollups, org daily usage & heartbeat."""

from __future__ import annotations

from celery import shared_task

from apps.alerts.tasks import _run_with_lock
from apps.monitoring.metrics import note_beat_heartbeat
from apps.monitoring.services_aggregates import (
    build_alert_stats_for_day,
    build_metric_daily_for_day,
    build_metric_hourly_for_window,
    build_org_usage_for_day,
    build_slot_uptime_for_day,
)


@shared_task(name="monitoring.beat_heartbeat", soft_time_limit=30, time_limit=45)
def beat_heartbeat() -> dict:
    note_beat_heartbeat()
    return {"ok": True}


@shared_task(name="aggregates.build_metric_hourly", soft_time_limit=600, time_limit=660)
def build_metric_hourly() -> dict:
    return _run_with_lock(
        "aggregates_build_metric_hourly",
        600,
        lambda: {"written": build_metric_hourly_for_window()},
    )


@shared_task(name="aggregates.build_metric_daily", soft_time_limit=900, time_limit=960)
def build_metric_daily() -> dict:
    return _run_with_lock(
        "aggregates_build_metric_daily",
        900,
        lambda: {"written": build_metric_daily_for_day()},
    )


@shared_task(name="aggregates.build_alert_stats", soft_time_limit=600, time_limit=660)
def build_alert_stats() -> dict:
    return _run_with_lock(
        "aggregates_build_alert_stats",
        600,
        lambda: {"written": build_alert_stats_for_day()},
    )


@shared_task(name="aggregates.build_slot_uptime", soft_time_limit=600, time_limit=660)
def build_slot_uptime() -> dict:
    return _run_with_lock(
        "aggregates_build_slot_uptime",
        600,
        lambda: {"written": build_slot_uptime_for_day()},
    )


@shared_task(name="monitoring.build_org_usage", soft_time_limit=600, time_limit=660)
def build_org_usage() -> dict:
    return _run_with_lock(
        "monitoring_build_org_usage",
        600,
        lambda: {"written": build_org_usage_for_day()},
    )
