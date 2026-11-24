"""Backfill daily aggregates, alert stats, slot uptime & org daily usage."""

from __future__ import annotations

from datetime import date, timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.monitoring.services_aggregates import (
    build_alert_stats_for_day,
    build_metric_daily_for_day,
    build_org_usage_for_day,
    build_slot_uptime_for_day,
)


class Command(BaseCommand):
    help = "Backfill daily metric, alert, uptime & usage rollups for the last N days."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=7, help="Number of past days to backfill")

    def handle(self, *args, **options):
        days = max(1, options["days"])
        today = timezone.now().date()
        for offset in range(1, days + 1):
            day: date = today - timedelta(days=offset)
            m = build_metric_daily_for_day(day)
            a = build_alert_stats_for_day(day)
            u = build_slot_uptime_for_day(day)
            o = build_org_usage_for_day(day)
            self.stdout.write(f"{day}: metrics={m} alerts={a} uptime={u} usage={o}")
