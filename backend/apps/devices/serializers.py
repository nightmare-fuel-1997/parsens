"""Serializers for SensorGroup, SensorSlot, RoC config, Hardware Swap & Photos."""

from __future__ import annotations

from rest_framework import serializers

from apps.devices.models import ROC_SCALAR_BOUNDS, ROC_THRESHOLD_BOUNDS


class SensorGroupCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=150)
    code = serializers.CharField(max_length=50, required=False, allow_null=True, allow_blank=True)
    description = serializers.CharField(required=False, allow_null=True, allow_blank=True)


class SensorGroupUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=150, required=False)
    code = serializers.CharField(max_length=50, required=False, allow_null=True, allow_blank=True)
    description = serializers.CharField(required=False, allow_null=True, allow_blank=True)


class SensorGroupOutSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    org_id = serializers.UUIDField()
    name = serializers.CharField()
    code = serializers.CharField(allow_null=True)
    description = serializers.CharField(allow_null=True)
    slot_count = serializers.IntegerField(required=False)
    created_at = serializers.DateTimeField(allow_null=True)


class SensorSlotCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=150)
    group_id = serializers.IntegerField(required=False, allow_null=True)
    code = serializers.CharField(max_length=50, required=False, allow_null=True, allow_blank=True)
    location_note = serializers.CharField(
        max_length=255, required=False, allow_null=True, allow_blank=True
    )
    report_interval_sec = serializers.IntegerField(
        required=False, min_value=15, max_value=3600, default=60
    )


class SensorSlotUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=150, required=False)
    group_id = serializers.IntegerField(required=False, allow_null=True)
    code = serializers.CharField(max_length=50, required=False, allow_null=True, allow_blank=True)
    location_note = serializers.CharField(
        max_length=255, required=False, allow_null=True, allow_blank=True
    )
    report_interval_sec = serializers.IntegerField(required=False, min_value=15, max_value=3600)


class SensorSlotOutSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    org_id = serializers.UUIDField()
    group_id = serializers.IntegerField(allow_null=True)
    group_name = serializers.CharField(allow_null=True)
    name = serializers.CharField()
    code = serializers.CharField(allow_null=True)
    location_note = serializers.CharField(allow_null=True)
    active_unit_id = serializers.CharField(allow_null=True)
    hardware_id = serializers.CharField(allow_null=True)
    provisioning_status = serializers.CharField()
    supported_metrics = serializers.ListField(child=serializers.CharField())
    report_interval_sec = serializers.IntegerField()
    roc_config = serializers.DictField()
    last_diag = serializers.DictField(allow_null=True)
    last_diag_at = serializers.DateTimeField(allow_null=True)
    created_at = serializers.DateTimeField(allow_null=True)


class RocConfigUpdateSerializer(serializers.Serializer):
    enabled = serializers.BooleanField(required=False)
    thresholds = serializers.DictField(child=serializers.FloatField(), required=False)
    exit_ratio = serializers.FloatField(required=False)
    settling_hold_sec = serializers.IntegerField(required=False)
    max_live_duration_sec = serializers.IntegerField(required=False)
    lockout_cooldown_sec = serializers.IntegerField(required=False)

    def validate(self, attrs):
        if "thresholds" in attrs:
            for metric, val in attrs["thresholds"].items():
                if metric not in ROC_THRESHOLD_BOUNDS:
                    raise serializers.ValidationError(f"unsupported RoC metric: {metric}")
                lo, hi = ROC_THRESHOLD_BOUNDS[metric]
                if not (lo <= float(val) <= hi):
                    raise serializers.ValidationError(
                        f"thresholds.{metric} must be between {lo} and {hi}"
                    )
        for field, (lo, hi) in ROC_SCALAR_BOUNDS.items():
            if field in attrs:
                val = attrs[field]
                if not (lo <= val <= hi):
                    raise serializers.ValidationError(f"{field} must be between {lo} and {hi}")
        return attrs


class RocConfigResponseSerializer(serializers.Serializer):
    slot_id = serializers.IntegerField()
    roc_config = serializers.DictField()
    config_version = serializers.IntegerField(allow_null=True)
    published = serializers.BooleanField()


class ReplaceUnitRequestSerializer(serializers.Serializer):
    new_unit_id = serializers.CharField(max_length=100)
    claim_code = serializers.CharField(max_length=100, required=False, allow_blank=True)
    replace_reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class ReplaceUnitResponseSerializer(serializers.Serializer):
    slot_id = serializers.IntegerField()
    old_unit_id = serializers.CharField(allow_null=True)
    new_unit_id = serializers.CharField()
    provisioning_status = serializers.CharField()
    published = serializers.BooleanField()


class HardwareHistoryOutSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    slot_id = serializers.IntegerField()
    unit_id = serializers.CharField()
    hardware_id = serializers.CharField()
    installed_at = serializers.DateTimeField()
    removed_at = serializers.DateTimeField(allow_null=True)
    replace_reason = serializers.CharField(allow_null=True)


class DevicePhotoCreateSerializer(serializers.Serializer):
    file_url = serializers.CharField(max_length=500, required=False)
    description = serializers.CharField(max_length=255, required=False, allow_blank=True, allow_null=True)
    is_primary = serializers.BooleanField(required=False, default=False)


class DevicePhotoOutSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    slot_id = serializers.IntegerField()
    file_url = serializers.CharField()
    description = serializers.CharField(allow_null=True)
    is_primary = serializers.BooleanField()
    uploaded_at = serializers.DateTimeField(allow_null=True)
