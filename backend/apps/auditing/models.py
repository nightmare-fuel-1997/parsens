"""Parsense Auditing — tenant activity trail & org-less platform audit trail."""

from __future__ import annotations

import uuid

from django.db import models
from django.db.models import F
from django.db.models.functions import Now


class AccountActivityLog(models.Model):
    """Immutable tenant-scoped audit trail (RLS enforced via org)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    timestamp = models.DateTimeField(db_default=Now())
    actor = models.ForeignKey(
        "accounts.User", db_column="actor_id", on_delete=models.RESTRICT, related_name="+"
    )
    action = models.CharField(max_length=100)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    org = models.ForeignKey("tenants.Organization", on_delete=models.RESTRICT, related_name="+")
    group = models.ForeignKey(
        "devices.SensorGroup",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    slot = models.ForeignKey(
        "devices.SensorSlot",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    details = models.JSONField(null=True, blank=True)

    class Meta:
        db_table = "account_activity_logs"
        indexes = [
            models.Index(
                F("org"),
                F("group"),
                F("slot"),
                F("timestamp").desc(),
                name="idx_logs_hierarchy",
            ),
        ]


class PlatformAuditLog(models.Model):
    """Org-less platform audit trail (factory units, org lifecycle, staff ops)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    timestamp = models.DateTimeField(db_default=Now())
    actor = models.ForeignKey(
        "accounts.User",
        db_column="actor_id",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    action = models.CharField(max_length=100)
    target_type = models.CharField(max_length=50, null=True, blank=True)
    target_id = models.CharField(max_length=100, null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    details = models.JSONField(null=True, blank=True)

    class Meta:
        db_table = "platform_audit_logs"
        indexes = [
            models.Index(
                F("target_type"),
                F("target_id"),
                F("timestamp").desc(),
                name="idx_platform_audit_target",
            ),
        ]
