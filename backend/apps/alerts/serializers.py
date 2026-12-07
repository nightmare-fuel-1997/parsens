"""Serializers for Parsense Alerts, Thresholds, Profiles, Mutes & Subscriptions."""

from __future__ import annotations

import math

from rest_framework import serializers

from apps.alerts.models import ALERT_METRIC_CODES, ALERT_SEVERITIES, THRESHOLD_SEVERITIES

_ALLOWED_RULE_KEYS = frozenset(
    {"min_value", "max_value", "breach_duration_sec", "hysteresis", "severity", "is_enabled"}
)


def _ensure_finite_float(val, field_name: str) -> float | None:
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise serializers.ValidationError({field_name: "Must be a valid number."})
    f = float(val)
    if not math.isfinite(f):
        raise serializers.ValidationError({field_name: "Must be finite."})
    return f


def _validate_threshold_rule_fields(attrs: dict) -> dict:
    min_v = attrs.get("min_value")
    max_v = attrs.get("max_value")
    hyst = attrs.get("hysteresis")
    if min_v is not None and not math.isfinite(float(min_v)):
        raise serializers.ValidationError({"min_value": "Must be finite."})
    if max_v is not None and not math.isfinite(float(max_v)):
        raise serializers.ValidationError({"max_value": "Must be finite."})
    if hyst is not None and not math.isfinite(float(hyst)):
        raise serializers.ValidationError({"hysteresis": "Must be finite."})
    if min_v is not None and max_v is not None and float(min_v) >= float(max_v):
        raise serializers.ValidationError({"min_value": "min_value must be less than max_value."})
    return attrs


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

    def validate(self, attrs):
        return _validate_threshold_rule_fields(attrs)


class SlotThresholdUpdateSerializer(serializers.Serializer):
    min_value = serializers.FloatField(required=False, allow_null=True)
    max_value = serializers.FloatField(required=False, allow_null=True)
    breach_duration_sec = serializers.IntegerField(min_value=0, max_value=86400, required=False, allow_null=True)
    hysteresis = serializers.FloatField(min_value=0.0, required=False, allow_null=True)
    severity = serializers.ChoiceField(choices=list(THRESHOLD_SEVERITIES), required=False)
    is_enabled = serializers.BooleanField(required=False)

    def validate(self, attrs):
        return _validate_threshold_rule_fields(attrs)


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

    def validate_name(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Profile name cannot be blank.")
        return cleaned

    def validate_rules(self, value: dict) -> dict:
        if not value:
            raise serializers.ValidationError("At least one metric rule is required.")
        cleaned_rules: dict[str, dict] = {}
        for metric_code, raw_rule in value.items():
            if metric_code not in ALERT_METRIC_CODES:
                raise serializers.ValidationError(f"Unsupported metric_code: {metric_code}")
            if not isinstance(raw_rule, dict):
                raise serializers.ValidationError(f"Rule for '{metric_code}' must be an object.")
            unknown = set(raw_rule.keys()) - _ALLOWED_RULE_KEYS
            if unknown:
                raise serializers.ValidationError(
                    f"Unsupported keys for '{metric_code}': {', '.join(sorted(unknown))}"
                )
            min_v = _ensure_finite_float(raw_rule.get("min_value"), f"{metric_code}.min_value")
            max_v = _ensure_finite_float(raw_rule.get("max_value"), f"{metric_code}.max_value")
            if min_v is not None and max_v is not None and min_v >= max_v:
                raise serializers.ValidationError(
                    {metric_code: "min_value must be less than max_value."}
                )
            hyst = _ensure_finite_float(raw_rule.get("hysteresis"), f"{metric_code}.hysteresis")
            if hyst is not None and hyst < 0:
                raise serializers.ValidationError({metric_code: "hysteresis must be >= 0."})
            dur = raw_rule.get("breach_duration_sec")
            if dur is not None:
                if isinstance(dur, bool) or not isinstance(dur, int) or dur < 0 or dur > 86400:
                    raise serializers.ValidationError(
                        {metric_code: "breach_duration_sec must be an integer between 0 and 86400."}
                    )
            sev = raw_rule.get("severity", "CRITICAL")
            if sev not in THRESHOLD_SEVERITIES:
                raise serializers.ValidationError({metric_code: f"Invalid severity '{sev}'."})
            is_enabled = raw_rule.get("is_enabled", True)
            if not isinstance(is_enabled, bool):
                raise serializers.ValidationError({metric_code: "is_enabled must be boolean."})
            cleaned_rules[metric_code] = {
                "min_value": min_v,
                "max_value": max_v,
                "breach_duration_sec": dur,
                "hysteresis": hyst,
                "severity": sev,
                "is_enabled": is_enabled,
            }
        return cleaned_rules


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

    def validate_reason(self, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Mute reason cannot be blank.")
        return cleaned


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
