"""Parsense Monitoring — Daily usage, metric rollups, alert stats & slot uptime."""

from __future__ import annotations

from django.db import models
from django.db.models.functions import Now


class OrgDailyUsage(models.Model):
    """Per-organization daily usage and cost estimate."""

    id = models.AutoField(primary_key=True)
    day = models.DateField()
    org = models.ForeignKey("tenants.Organization", on_delete=models.RESTRICT, related_name="+")
    active_slots = models.IntegerField(default=0)
    telemetry_messages = models.IntegerField(default=0)
    alerts_fired = models.IntegerField(default=0)
    estimated_cost_usd = models.DecimalField(max_digits=10, decimal_places=4, default=0)
    computed_at = models.DateTimeField(null=True, db_default=Now())

    class Meta:
        db_table = "org_daily_usage"
        constraints = [
            models.UniqueConstraint(fields=["org", "day"], name="uq_org_daily_usage_org_day"),
        ]
        indexes = [
            models.Index(fields=["day"], name="idx_org_daily_usage_day"),
        ]


class MetricDailyAggregate(models.Model):
    """Permanent daily metric summary per SensorSlot & metric_key."""

    id = models.AutoField(primary_key=True)
    day = models.DateField()
    org = models.ForeignKey("tenants.Organization", on_delete=models.RESTRICT, related_name="+")
    slot = models.ForeignKey("devices.SensorSlot", on_delete=models.RESTRICT, related_name="+")
    metric_key = models.CharField(max_length=20)
    avg_val = models.DecimalField(max_digits=10, decimal_places=4, null=True)
    min_val = models.DecimalField(max_digits=10, decimal_places=4, null=True)
    max_val = models.DecimalField(max_digits=10, decimal_places=4, null=True)
    stddev_val = models.DecimalField(max_digits=10, decimal_places=4, null=True)
    sample_count = models.IntegerField(default=0)

    class Meta:
        db_table = "metric_daily_aggregates"
        constraints = [
            models.UniqueConstraint(
                fields=["org", "slot", "metric_key", "day"],
                name="uq_metric_daily_agg",
            ),
        ]
        indexes = [
            models.Index(fields=["org", "day"], name="idx_metric_daily_org_day"),
        ]


class AlertDailyStat(models.Model):
    """Daily alert volume and MTTA statistics per SensorSlot."""

    id = models.AutoField(primary_key=True)
    day = models.DateField()
    org = models.ForeignKey("tenants.Organization", on_delete=models.RESTRICT, related_name="+")
    slot = models.ForeignKey("devices.SensorSlot", on_delete=models.RESTRICT, related_name="+")
    total_alerts = models.IntegerField(default=0)
    resolved_alerts = models.IntegerField(default=0)
    avg_ack_seconds = models.IntegerField(null=True, blank=True)
    max_tier = models.IntegerField(default=1)

    class Meta:
        db_table = "alert_daily_stats"
        constraints = [
            models.UniqueConstraint(
                fields=["org", "slot", "day"],
                name="uq_alert_daily_stat",
            ),
        ]


class SlotDailyUptime(models.Model):
    """Daily connectivity availability ratio (1-minute expected windows) per SensorSlot."""

    id = models.AutoField(primary_key=True)
    day = models.DateField()
    org = models.ForeignKey("tenants.Organization", on_delete=models.RESTRICT, related_name="+")
    slot = models.ForeignKey("devices.SensorSlot", on_delete=models.RESTRICT, related_name="+")
    expected_minutes = models.IntegerField(default=1440)
    received_minutes = models.IntegerField(default=0)
    uptime_pct = models.DecimalField(max_digits=6, decimal_places=2, default=0)

    class Meta:
        db_table = "slot_daily_uptime"
        constraints = [
            models.UniqueConstraint(
                fields=["org", "slot", "day"],
                name="uq_slot_daily_uptime",
            ),
        ]
