"""Parsense Alerts — ThresholdProfiles, SlotThresholds, Alerts, Acknowledgements, Mutes & Subscriptions."""

from __future__ import annotations

import uuid

from django.db import models
from django.db.models import Q
from django.db.models.functions import Now

ALERT_METRIC_CODES = ("temp", "humidity", "pressure")
THRESHOLD_SEVERITIES = ("WARNING", "CRITICAL")
ALERT_SEVERITIES = ("WARNING", "CRITICAL", "EMERGENCY")
ALERT_TYPES = (
    "THRESHOLD_HIGH",
    "THRESHOLD_LOW",
    "VELOCITY_SPIKE",
    "SENSOR_FAULT",
    "DEVICE_OFFLINE",
    "LIVE_LOCKOUT",
)
ALERT_STATUSES = (
    "ACTIVE_TIER_1",
    "ACTIVE_TIER_2",
    "ACTIVE_TIER_3",
    "ACKNOWLEDGED",
    "RESOLVED",
)


def default_alert_channels() -> list[str]:
    return ["in_app", "sms"]


class ThresholdProfile(models.Model):
    """Reusable per-organization environmental threshold preset."""

    id = models.AutoField(primary_key=True)
    org = models.ForeignKey("tenants.Organization", on_delete=models.RESTRICT, related_name="+")
    name = models.CharField(max_length=150)
    description = models.TextField(null=True, blank=True)
    rules = models.JSONField(default=dict)
    created_by = models.ForeignKey(
        "accounts.User",
        db_column="created_by",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    created_at = models.DateTimeField(null=True, db_default=Now())

    class Meta:
        db_table = "threshold_profiles"
        constraints = [
            models.UniqueConstraint(fields=["org", "name"], name="uq_threshold_profiles_org_name"),
        ]
        indexes = [
            models.Index(fields=["org"], name="idx_threshold_profiles_org"),
        ]


class SlotThreshold(models.Model):
    """Effective min/max bounds for a SensorSlot metric."""

    id = models.AutoField(primary_key=True)
    org = models.ForeignKey("tenants.Organization", on_delete=models.RESTRICT, related_name="+")
    slot = models.ForeignKey(
        "devices.SensorSlot", on_delete=models.CASCADE, related_name="thresholds"
    )
    profile = models.ForeignKey(
        ThresholdProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="slot_thresholds",
    )
    metric_code = models.CharField(max_length=20)
    min_value = models.FloatField(null=True, blank=True)
    max_value = models.FloatField(null=True, blank=True)
    breach_duration_sec = models.IntegerField(null=True, blank=True)
    hysteresis = models.FloatField(null=True, blank=True)
    severity = models.CharField(max_length=20, default="CRITICAL")
    is_enabled = models.BooleanField(default=True)
    updated_by = models.ForeignKey(
        "accounts.User",
        db_column="updated_by",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    updated_at = models.DateTimeField(null=True, db_default=Now())

    class Meta:
        db_table = "slot_thresholds"
        constraints = [
            models.UniqueConstraint(fields=["slot", "metric_code"], name="uq_slot_thresholds_slot_metric"),
            models.CheckConstraint(
                check=Q(metric_code__in=list(ALERT_METRIC_CODES)),
                name="ck_slot_thresholds_metric",
            ),
            models.CheckConstraint(
                check=Q(severity__in=list(THRESHOLD_SEVERITIES)),
                name="ck_slot_thresholds_severity",
            ),
        ]
        indexes = [
            models.Index(fields=["org", "slot"], name="idx_slot_thresholds_org_slot"),
        ]


class AlertInstance(models.Model):
    """Real-time or escalated alert bound permanently to a logical SensorSlot."""

    alert_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey("tenants.Organization", on_delete=models.RESTRICT, related_name="+")
    slot = models.ForeignKey("devices.SensorSlot", on_delete=models.RESTRICT, related_name="alerts")
    alert_type = models.CharField(max_length=30)
    metric_code = models.CharField(max_length=20, null=True, blank=True)
    severity = models.CharField(max_length=20, default="CRITICAL")
    status = models.CharField(max_length=20, default="ACTIVE_TIER_1")
    trigger_value = models.FloatField(null=True, blank=True)
    threshold_value = models.FloatField(null=True, blank=True)
    message = models.TextField()
    triggered_at = models.DateTimeField(db_default=Now())
    escalated_tier2_at = models.DateTimeField(null=True, blank=True)
    escalated_tier3_at = models.DateTimeField(null=True, blank=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_reason = models.CharField(max_length=255, null=True, blank=True)

    class Meta:
        db_table = "alert_instances"
        constraints = [
            models.CheckConstraint(
                check=Q(alert_type__in=list(ALERT_TYPES)),
                name="ck_alert_instances_type",
            ),
            models.CheckConstraint(
                check=Q(severity__in=list(ALERT_SEVERITIES)),
                name="ck_alert_instances_severity",
            ),
            models.CheckConstraint(
                check=Q(status__in=list(ALERT_STATUSES)),
                name="ck_alert_instances_status",
            ),
        ]
        indexes = [
            models.Index(fields=["org", "status", "triggered_at"], name="idx_alerts_org_status"),
            models.Index(
                fields=["slot", "status"],
                name="idx_alerts_slot_active",
                condition=~Q(status="RESOLVED"),
            ),
        ]


class AlertAcknowledgement(models.Model):
    """Operator/Owner acknowledgement entry initiating temporary escalation pause."""

    id = models.AutoField(primary_key=True)
    org = models.ForeignKey("tenants.Organization", on_delete=models.RESTRICT, related_name="+")
    alert = models.ForeignKey(
        AlertInstance, on_delete=models.CASCADE, related_name="acknowledgements"
    )
    acknowledged_by = models.ForeignKey(
        "accounts.User",
        db_column="acknowledged_by",
        on_delete=models.RESTRICT,
        related_name="+",
    )
    acknowledged_at = models.DateTimeField(db_default=Now())
    note = models.TextField(null=True, blank=True)

    class Meta:
        db_table = "alert_acknowledgements"
        indexes = [
            models.Index(fields=["org", "alert"], name="idx_alert_ack_org_alert"),
        ]


class MaintenanceMute(models.Model):
    """Scheduled maintenance suppression window for a slot, group, or entire org."""

    id = models.AutoField(primary_key=True)
    org = models.ForeignKey("tenants.Organization", on_delete=models.RESTRICT, related_name="+")
    group = models.ForeignKey(
        "devices.SensorGroup",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="maintenance_mutes",
    )
    slot = models.ForeignKey(
        "devices.SensorSlot",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="maintenance_mutes",
    )
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    reason = models.CharField(max_length=255)
    created_by = models.ForeignKey(
        "accounts.User",
        db_column="created_by",
        on_delete=models.RESTRICT,
        related_name="+",
    )
    created_at = models.DateTimeField(null=True, db_default=Now())

    class Meta:
        db_table = "maintenance_mutes"
        indexes = [
            models.Index(fields=["org", "starts_at", "ends_at"], name="idx_maint_mute_org_window"),
        ]


class AlertSubscription(models.Model):
    """Per-user notification preference scoped optionally to group or slot."""

    id = models.AutoField(primary_key=True)
    org = models.ForeignKey("tenants.Organization", on_delete=models.RESTRICT, related_name="+")
    user = models.ForeignKey(
        "accounts.User",
        on_delete=models.CASCADE,
        related_name="alert_subscriptions",
    )
    group = models.ForeignKey(
        "devices.SensorGroup",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
    )
    slot = models.ForeignKey(
        "devices.SensorSlot",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="+",
    )
    min_severity = models.CharField(max_length=20, default="WARNING")
    channels = models.JSONField(default=default_alert_channels)
    is_enabled = models.BooleanField(default=True)
    created_at = models.DateTimeField(null=True, db_default=Now())

    class Meta:
        db_table = "alert_subscriptions"
        constraints = [
            models.CheckConstraint(
                check=Q(min_severity__in=list(ALERT_SEVERITIES)),
                name="ck_alert_subscriptions_min_sev",
            ),
        ]
        indexes = [
            models.Index(fields=["org", "user"], name="idx_alert_subs_org_user"),
        ]
