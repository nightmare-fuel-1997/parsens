"""Parsense Provisioning — installation requests, installer jobs, and DeviceCommand lifecycle."""

from __future__ import annotations

import uuid

from django.db import models
from django.db.models import Q
from django.db.models.functions import Now

REQUEST_STATUSES = ("PENDING", "APPROVED", "REJECTED", "COMPLETED")
JOB_STATUSES = ("ASSIGNED", "IN_PROGRESS", "SUBMITTED", "COMPLETED", "CANCELLED")
COMMAND_ACTIONS = ("PROVISION", "DIAG", "REBOOT", "REFRESH_CFG", "SET_ROC")
COMMAND_STATUSES = ("SENT", "ACK", "SUCCESS", "FAILED", "EXPIRED", "TIMED_OUT")


class InstallationRequest(models.Model):
    """Org-initiated request for platform installer onboarding of new SensorSlots."""

    id = models.AutoField(primary_key=True)
    org = models.ForeignKey("tenants.Organization", on_delete=models.RESTRICT, related_name="+")
    requested_by = models.ForeignKey(
        "accounts.User",
        db_column="requested_by",
        on_delete=models.RESTRICT,
        related_name="+",
    )
    requested_slot_count = models.IntegerField(default=1)
    notes = models.TextField(null=True, blank=True)
    status = models.CharField(max_length=20, default="PENDING")
    reviewed_by = models.ForeignKey(
        "accounts.User",
        db_column="reviewed_by",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(null=True, db_default=Now())

    class Meta:
        db_table = "installation_requests"
        constraints = [
            models.CheckConstraint(
                check=Q(status__in=list(REQUEST_STATUSES)),
                name="ck_installation_requests_status",
            ),
        ]
        indexes = [
            models.Index(fields=["org", "status"], name="idx_inst_req_org_status"),
        ]


class InstallationJob(models.Model):
    """Field installer assignment authorized to claim & bind units for one org."""

    id = models.AutoField(primary_key=True)
    org = models.ForeignKey("tenants.Organization", on_delete=models.RESTRICT, related_name="+")
    request = models.ForeignKey(
        InstallationRequest,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="jobs",
    )
    assigned_installer = models.ForeignKey(
        "accounts.User",
        db_column="assigned_installer",
        on_delete=models.RESTRICT,
        related_name="+",
    )
    status = models.CharField(max_length=20, default="ASSIGNED")
    slots_bound_count = models.IntegerField(default=0)
    notes = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(null=True, db_default=Now())
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "installation_jobs"
        constraints = [
            models.CheckConstraint(
                check=Q(status__in=list(JOB_STATUSES)),
                name="ck_installation_jobs_status",
            ),
        ]
        indexes = [
            models.Index(fields=["org", "status"], name="idx_inst_jobs_org_status"),
            models.Index(fields=["assigned_installer", "status"], name="idx_inst_jobs_installer"),
        ]


class DeviceCommand(models.Model):
    """Downlink MQTT control command sent on `d/{unit_id}/cmd` with ACK/result tracking."""

    command_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org = models.ForeignKey("tenants.Organization", on_delete=models.RESTRICT, related_name="+")
    slot = models.ForeignKey(
        "devices.SensorSlot", on_delete=models.RESTRICT, related_name="commands"
    )
    unit = models.ForeignKey(
        "devices.DeviceUnit",
        db_column="unit_id",
        on_delete=models.RESTRICT,
        related_name="commands",
    )
    action = models.CharField(max_length=30)
    params = models.JSONField(default=dict)
    status = models.CharField(max_length=20, default="SENT")
    result = models.JSONField(null=True, blank=True)
    error_detail = models.TextField(null=True, blank=True)
    issued_by = models.ForeignKey(
        "accounts.User",
        db_column="issued_by",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    created_at = models.DateTimeField(null=True, db_default=Now())
    ack_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField()
    legal_hold = models.BooleanField(default=False)

    class Meta:
        db_table = "device_commands"
        constraints = [
            models.CheckConstraint(
                check=Q(action__in=list(COMMAND_ACTIONS)),
                name="ck_device_commands_action",
            ),
            models.CheckConstraint(
                check=Q(status__in=list(COMMAND_STATUSES)),
                name="ck_device_commands_status",
            ),
        ]
        indexes = [
            models.Index(
                fields=["status", "expires_at"],
                name="idx_device_cmd_pending",
                condition=Q(status__in=["SENT", "ACK"]),
            ),
            models.Index(fields=["org", "slot", "created_at"], name="idx_device_cmd_slot"),
        ]
