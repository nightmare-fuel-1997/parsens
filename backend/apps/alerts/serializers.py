"""Serializers for Parsense Alerts, Thresholds, Profiles, Mutes & Subscriptions."""

from __future__ import annotations

from rest_framework import serializers

from apps.alerts.models import ALERT_METRIC_CODES, ALERT_SEVERITIES, THRESHOLD_SEVERITIES


class AlertOutSerializer(serializers.Serializer):
    alert_id = serializers.UUIDField()
    slot_id = serializers.IntegerField()
    slot_name = serializers.CharField(allow_null=True)
    alert_type = serializers.CharField()
    metric_code = serializers.CharField(allow_null=True)
    severity = serializers.CharField()
    status = serializers.CharField()
    trigger_value = serializers.FloatField(allow_null=True)
    threshold_value = serializers.FloatField(allow_null=True)
    message = serializers.CharField()
    triggered_at = serializers.DateTimeField()
    jalali_triggered_at = serializers.CharField()
    escalated_tier2_at = serializers.DateTimeField(allow_null=True)
    escalated_tier3_at = serializers.DateTimeField(allow_null=True)
    acknowledged_at = serializers.DateTimeField(allow_null=True)
    resolved_at = serializers.DateTimeField(allow_null=True)
    resolved_reason = serializers.CharField(allow_null=True)


class AlertAckRequestSerializer(serializers.Serializer):
    note = serializers.CharField(required=False, allow_blank=True, default="")


class AlertResolveRequestSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, default="manual_resolve")


class SlotThresholdUpsertSerializer(serializers.Serializer):
    slot_id = serializers.IntegerField()
    metric_code = serializers.ChoiceField(choices=list(ALERT_METRIC_CODES))
    min_value = serializers.FloatField(required=False, allow_null=True)
    max_value = serializers.FloatField(required=False, allow_null=True)
    breach_duration_sec = serializers.IntegerField(min_value=0, max_value=86400, required=False, allow_null=True)
    hysteresis = serializers.FloatField(min_value=0.0, required=False, allow_null=True)
    severity = serializers.ChoiceField(choices=list(THRESHOLD_SEVERITIES), required=False, default="CRITICAL")
    is_enabled = serializers.BooleanField(required=False, default=True)


class SlotThresholdUpdateSerializer(serializers.Serializer):
    min_value = serializers.FloatField(required=False, allow_null=True)
    max_value = serializers.FloatField(required=False, allow_null=True)
    breach_duration_sec = serializers.IntegerField(min_value=0, max_value=86400, required=False, allow_null=True)
    hysteresis = serializers.FloatField(min_value=0.0, required=False, allow_null=True)
    severity = serializers.ChoiceField(choices=list(THRESHOLD_SEVERITIES), required=False)
    is_enabled = serializers.BooleanField(required=False)


class SlotThresholdOutSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    slot_id = serializers.IntegerField()
    profile_id = serializers.IntegerField(allow_null=True)
    metric_code = serializers.CharField()
    min_value = serializers.FloatField(allow_null=True)
    max_value = serializers.FloatField(allow_null=True)
    breach_duration_sec = serializers.IntegerField(allow_null=True)
    hysteresis = serializers.FloatField(allow_null=True)
    severity = serializers.CharField()
    is_enabled = serializers.BooleanField()


class ThresholdProfileCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=150)
    description = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    rules = serializers.DictField()


class ThresholdProfileOutSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    description = serializers.CharField(allow_null=True)
    rules = serializers.DictField()
    created_at = serializers.DateTimeField(allow_null=True)


class ApplyProfileRequestSerializer(serializers.Serializer):
    profile_id = serializers.IntegerField()


class MaintenanceMuteCreateSerializer(serializers.Serializer):
    group_id = serializers.IntegerField(required=False, allow_null=True)
    slot_id = serializers.IntegerField(required=False, allow_null=True)
    starts_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField()
    reason = serializers.CharField(max_length=255)


class MaintenanceMuteOutSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    group_id = serializers.IntegerField(allow_null=True)
    slot_id = serializers.IntegerField(allow_null=True)
    starts_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField()
    reason = serializers.CharField()


class AlertSubscriptionCreateSerializer(serializers.Serializer):
    group_id = serializers.IntegerField(required=False, allow_null=True)
    slot_id = serializers.IntegerField(required=False, allow_null=True)
    min_severity = serializers.ChoiceField(choices=list(ALERT_SEVERITIES), required=False, default="WARNING")
    channels = serializers.ListField(
        child=serializers.ChoiceField(choices=["in_app", "sms", "email"]),
        required=False,
        default=["in_app", "sms"],
    )
    is_enabled = serializers.BooleanField(required=False, default=True)


class AlertSubscriptionOutSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    user_id = serializers.IntegerField()
    group_id = serializers.IntegerField(allow_null=True)
    slot_id = serializers.IntegerField(allow_null=True)
    min_severity = serializers.CharField()
    channels = serializers.ListField(child=serializers.CharField())
    is_enabled = serializers.BooleanField()
