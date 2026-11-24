"""Ops serializers (audit logs, reconciliation, password change, sessions)."""

from __future__ import annotations

from rest_framework import serializers


class AuditLogOutSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    timestamp = serializers.DateTimeField()
    jalali_timestamp = serializers.CharField()
    actor_id = serializers.IntegerField()
    actor_username = serializers.CharField(allow_null=True)
    action = serializers.CharField()
    ip_address = serializers.CharField(allow_null=True)
    group_id = serializers.IntegerField(allow_null=True)
    slot_id = serializers.IntegerField(allow_null=True)
    details = serializers.DictField(allow_null=True)


class ReconciliationOutSerializer(serializers.Serializer):
    day = serializers.DateField()
    org_id = serializers.UUIDField()
    provisioned_slots = serializers.IntegerField()
    telemetry_rows = serializers.IntegerField()
    alerts_triggered = serializers.IntegerField()
    open_alerts = serializers.IntegerField()
    commands_issued = serializers.IntegerField()
    commands_timed_out = serializers.IntegerField()


class PasswordChangeRequestSerializer(serializers.Serializer):
    old_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True, min_length=8)


class UserSessionOutSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    created_at = serializers.DateTimeField(allow_null=True)
    last_seen_at = serializers.DateTimeField(allow_null=True)
    ip = serializers.CharField(allow_null=True)
    user_agent = serializers.CharField(allow_null=True)
    current = serializers.BooleanField()
    revoked_at = serializers.DateTimeField(allow_null=True)
