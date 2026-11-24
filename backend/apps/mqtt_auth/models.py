"""MQTT auth — DeviceUnit broker credentials and literal-topic EMQX ACL rules."""

from __future__ import annotations

from django.db import models
from django.db.models import Q
from django.db.models.functions import Now


class MqttDeviceCredential(models.Model):
    """Broker credentials keyed by DeviceUnit.unit_id (device_id) and MQTT username.

    Passwords MUST be bcrypt ($2b$...) for native verification by EMQX 5.5's
    PostgreSQL authn backend.
    """

    device_id = models.CharField(max_length=100, unique=True)
    username = models.CharField(max_length=100, unique=True)
    password_hash = models.CharField(max_length=255)
    pending_password_hash = models.CharField(max_length=255, null=True, blank=True)
    pending_since = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True, null=True)
    created_at = models.DateTimeField(null=True, db_default=Now())
    last_rotated_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "mqtt_device_credentials"


class MqttAclRule(models.Model):
    """Per-username literal MQTT topic rules consumed by EMQX (no_match = deny)."""

    username = models.CharField(max_length=100)
    topic = models.CharField(max_length=255)
    permission = models.CharField(max_length=10)
    action = models.CharField(max_length=10)

    class Meta:
        db_table = "mqtt_acl_rules"
        constraints = [
            models.CheckConstraint(
                check=Q(permission__in=["allow", "deny"]),
                name="ck_mqtt_acl_rules_permission",
            ),
            models.CheckConstraint(
                check=Q(action__in=["publish", "subscribe", "all"]),
                name="ck_mqtt_acl_rules_action",
            ),
        ]
        indexes = [
            models.Index(fields=["username"], name="idx_mqtt_acl_user"),
        ]
