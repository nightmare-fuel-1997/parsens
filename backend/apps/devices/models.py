"""Parsense Devices — SensorGroups, DeviceUnits (physical), SensorSlots (logical),
SensorHardwareHistory, and DevicePhotos.
"""

from __future__ import annotations

from django.db import models
from django.db.models import Q
from django.db.models.functions import Now

DEVICE_UNIT_STATES = ("REGISTERED", "BOUND", "RETIRED", "REVOKED")
SLOT_PROVISIONING_STATUSES = (
    "PENDING_INSTALLATION",
    "PROVISIONED",
    "SUSPENDED",
    "DECOMMISSIONED",
)

DEFAULT_ROC_CONFIG = {
    "enabled": True,
    "thresholds": {
        "temp": 0.8,
        "humidity": 4.0,
        "pressure": 1.5,
    },
    "exit_ratio": 0.3,
    "settling_hold_sec": 30,
    "max_live_duration_sec": 180,
    "lockout_cooldown_sec": 600,
}

ROC_THRESHOLD_BOUNDS = {
    "temp": (0.2, 5.0),
    "humidity": (1.0, 20.0),
    "pressure": (0.3, 10.0),
}

ROC_SCALAR_BOUNDS = {
    "exit_ratio": (0.1, 0.8),
    "settling_hold_sec": (10, 120),
    "max_live_duration_sec": (30, 600),
    "lockout_cooldown_sec": (60, 3600),
}


def default_supported_metrics() -> list[str]:
    """Every sensor pack starts with temp & humidity; pressure is auto-discovered."""
    return ["temp", "humidity"]


def effective_roc_config(raw: dict | None) -> dict:
    """Deep-merge a SensorSlot's stored roc_config over firmware defaults."""
    base_thresholds = dict(DEFAULT_ROC_CONFIG["thresholds"])
    raw_dict = raw if isinstance(raw, dict) else {}
    raw_thresholds = raw_dict.get("thresholds")
    if isinstance(raw_thresholds, dict):
        for metric, bounds in ROC_THRESHOLD_BOUNDS.items():
            val = raw_thresholds.get(metric)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                lo, hi = bounds
                if lo <= float(val) <= hi:
                    base_thresholds[metric] = round(float(val), 4)

    return {
        "enabled": (
            bool(raw_dict["enabled"])
            if isinstance(raw_dict.get("enabled"), bool)
            else DEFAULT_ROC_CONFIG["enabled"]
        ),
        "thresholds": base_thresholds,
        "exit_ratio": (
            round(float(raw_dict["exit_ratio"]), 4)
            if isinstance(raw_dict.get("exit_ratio"), (int, float))
            and not isinstance(raw_dict.get("exit_ratio"), bool)
            and ROC_SCALAR_BOUNDS["exit_ratio"][0]
            <= float(raw_dict["exit_ratio"])
            <= ROC_SCALAR_BOUNDS["exit_ratio"][1]
            else DEFAULT_ROC_CONFIG["exit_ratio"]
        ),
        "settling_hold_sec": (
            int(raw_dict["settling_hold_sec"])
            if isinstance(raw_dict.get("settling_hold_sec"), int)
            and not isinstance(raw_dict.get("settling_hold_sec"), bool)
            and ROC_SCALAR_BOUNDS["settling_hold_sec"][0]
            <= int(raw_dict["settling_hold_sec"])
            <= ROC_SCALAR_BOUNDS["settling_hold_sec"][1]
            else DEFAULT_ROC_CONFIG["settling_hold_sec"]
        ),
        "max_live_duration_sec": (
            int(raw_dict["max_live_duration_sec"])
            if isinstance(raw_dict.get("max_live_duration_sec"), int)
            and not isinstance(raw_dict.get("max_live_duration_sec"), bool)
            and ROC_SCALAR_BOUNDS["max_live_duration_sec"][0]
            <= int(raw_dict["max_live_duration_sec"])
            <= ROC_SCALAR_BOUNDS["max_live_duration_sec"][1]
            else DEFAULT_ROC_CONFIG["max_live_duration_sec"]
        ),
        "lockout_cooldown_sec": (
            int(raw_dict["lockout_cooldown_sec"])
            if isinstance(raw_dict.get("lockout_cooldown_sec"), int)
            and not isinstance(raw_dict.get("lockout_cooldown_sec"), bool)
            and ROC_SCALAR_BOUNDS["lockout_cooldown_sec"][0]
            <= int(raw_dict["lockout_cooldown_sec"])
            <= ROC_SCALAR_BOUNDS["lockout_cooldown_sec"][1]
            else DEFAULT_ROC_CONFIG["lockout_cooldown_sec"]
        ),
    }


class SensorGroup(models.Model):
    """Optional single-level organizational grouping of SensorSlots."""

    id = models.AutoField(primary_key=True)
    org = models.ForeignKey("tenants.Organization", on_delete=models.RESTRICT, related_name="+")
    name = models.CharField(max_length=150)
    code = models.CharField(max_length=50, null=True, blank=True)
    description = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(null=True, db_default=Now())
    created_by = models.ForeignKey(
        "accounts.User",
        db_column="created_by",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        db_table = "sensor_groups"
        constraints = [
            models.UniqueConstraint(fields=["org", "name"], name="uq_sensor_groups_org_name"),
        ]
        indexes = [
            models.Index(fields=["org"], name="idx_sensor_groups_org"),
        ]


class DeviceUnit(models.Model):
    """Org-less physical hardware inventory (STM32 + 4G sensor pack)."""

    unit_id = models.CharField(max_length=100, primary_key=True)
    hardware_id = models.CharField(max_length=100, unique=True)
    claim_code_hash = models.CharField(max_length=255, null=True, blank=True)
    claimed_at = models.DateTimeField(null=True, blank=True)
    model = models.CharField(max_length=50, null=True, blank=True)
    fw_version = models.CharField(max_length=50, null=True, blank=True)
    batch = models.CharField(max_length=50, null=True, blank=True)
    state = models.CharField(max_length=20, default="REGISTERED")
    desired_config_version = models.IntegerField(default=1)
    applied_config_version = models.IntegerField(default=0)
    last_reported_at = models.DateTimeField(null=True, blank=True)
    last_diag = models.JSONField(null=True, blank=True)
    last_diag_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        "accounts.User",
        db_column="created_by",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="+",
    )
    created_at = models.DateTimeField(null=True, db_default=Now())
    bound_at = models.DateTimeField(null=True, blank=True)
    retired_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(null=True, blank=True)

    class Meta:
        db_table = "device_units"
        constraints = [
            models.CheckConstraint(
                check=Q(state__in=list(DEVICE_UNIT_STATES)),
                name="ck_device_units_state",
            ),
        ]
        indexes = [
            models.Index(fields=["state"], name="idx_device_units_state"),
        ]


class SensorSlot(models.Model):
    """Permanent logical monitoring point (owns telemetry, alerts, thresholds, scopes)."""

    id = models.AutoField(primary_key=True)
    org = models.ForeignKey("tenants.Organization", on_delete=models.RESTRICT, related_name="+")
    group = models.ForeignKey(
        SensorGroup,
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="slots",
    )
    name = models.CharField(max_length=150)
    code = models.CharField(max_length=50, null=True, blank=True)
    location_note = models.CharField(max_length=255, null=True, blank=True)
    active_unit = models.OneToOneField(
        DeviceUnit,
        db_column="active_unit_id",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="active_slot",
    )
    provisioning_status = models.CharField(max_length=30, default="PENDING_INSTALLATION")
    previous_provisioning_status = models.CharField(max_length=30, null=True, blank=True)
    supported_metrics = models.JSONField(default=default_supported_metrics)
    roc_config = models.JSONField(null=True, blank=True)
    report_interval_sec = models.IntegerField(default=60)
    created_at = models.DateTimeField(null=True, db_default=Now())
    created_by = models.ForeignKey(
        "accounts.User",
        db_column="created_by",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        db_table = "sensor_slots"
        constraints = [
            models.UniqueConstraint(fields=["org", "name"], name="uq_sensor_slots_org_name"),
            models.CheckConstraint(
                check=Q(provisioning_status__in=list(SLOT_PROVISIONING_STATUSES)),
                name="ck_sensor_slots_prov_status",
            ),
        ]
        indexes = [
            models.Index(fields=["org", "group"], name="idx_sensor_slots_org_group"),
            models.Index(fields=["org", "provisioning_status"], name="idx_sensor_slots_org_prov"),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding and self.pk is not None:
            existing_org_id = (
                SensorSlot.objects.filter(pk=self.pk).values_list("org_id", flat=True).first()
            )
            if existing_org_id is not None and str(existing_org_id) != str(self.org_id):
                raise ValueError("SensorSlot.org_id is immutable once created")
        super().save(*args, **kwargs)


class SensorHardwareHistory(models.Model):
    """Audit trail binding physical DeviceUnits to a permanent logical SensorSlot over time."""

    id = models.AutoField(primary_key=True)
    org = models.ForeignKey("tenants.Organization", on_delete=models.RESTRICT, related_name="+")
    slot = models.ForeignKey(
        SensorSlot, on_delete=models.RESTRICT, related_name="hardware_history"
    )
    unit = models.ForeignKey(
        DeviceUnit,
        db_column="unit_id",
        on_delete=models.RESTRICT,
        related_name="slot_history",
    )
    hardware_id = models.CharField(max_length=100)
    installed_at = models.DateTimeField(db_default=Now())
    removed_at = models.DateTimeField(null=True, blank=True)
    installed_by = models.ForeignKey(
        "accounts.User",
        db_column="installed_by",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="+",
    )
    removed_by = models.ForeignKey(
        "accounts.User",
        db_column="removed_by",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="+",
    )
    replace_reason = models.CharField(max_length=255, null=True, blank=True)

    class Meta:
        db_table = "sensor_hardware_history"
        indexes = [
            models.Index(
                fields=["slot"],
                name="idx_active_slot_hw",
                condition=Q(removed_at__isnull=True),
            ),
        ]


class DevicePhoto(models.Model):
    """Installation photo attached to a logical SensorSlot."""

    id = models.AutoField(primary_key=True)
    org = models.ForeignKey("tenants.Organization", on_delete=models.RESTRICT, related_name="+")
    slot = models.ForeignKey(SensorSlot, on_delete=models.CASCADE, related_name="photos")
    uploaded_by = models.ForeignKey(
        "accounts.User",
        db_column="uploaded_by",
        on_delete=models.RESTRICT,
        related_name="+",
    )
    uploaded_at = models.DateTimeField(null=True, db_default=Now())
    file_url = models.CharField(max_length=500)
    description = models.CharField(max_length=255, null=True, blank=True)
    is_primary = models.BooleanField(default=False)

    class Meta:
        db_table = "device_photos"
        constraints = [
            models.UniqueConstraint(
                fields=["slot"],
                condition=Q(is_primary=True),
                name="uq_device_photos_slot_primary",
            ),
        ]
        indexes = [
            models.Index(fields=["org", "slot"], name="idx_device_photos_org_slot"),
        ]
