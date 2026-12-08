"""Serializers for org-less factory DeviceUnit inventory endpoints."""

from __future__ import annotations

from django.core.validators import RegexValidator
from rest_framework import serializers


class UnitRegisterRequestSerializer(serializers.Serializer):
    unit_id = serializers.CharField(
        max_length=64,
        validators=[
            RegexValidator(
                r"^[A-Za-z0-9_.-]{1,64}$",
                message="unit_id may only contain ASCII letters, digits, '_', '.', and '-'",
            )
        ],
    )
    hardware_id = serializers.CharField(max_length=100)
    model = serializers.CharField(max_length=50, required=False, allow_blank=True, default="PARSENSE-TH-1")
    fw_version = serializers.CharField(max_length=50, required=False, allow_blank=True, default="1.0.0")
    batch = serializers.CharField(max_length=50, required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)


class UnitOutSerializer(serializers.Serializer):
    unit_id = serializers.CharField()
    hardware_id = serializers.CharField()
    state = serializers.CharField()
    model = serializers.CharField(allow_null=True)
    fw_version = serializers.CharField(allow_null=True)
    batch = serializers.CharField(allow_null=True)
    slot_id = serializers.IntegerField(allow_null=True)
    desired_config_version = serializers.IntegerField()
    applied_config_version = serializers.IntegerField()
    credential_active = serializers.BooleanField()
    created_at = serializers.DateTimeField(allow_null=True)
    bound_at = serializers.DateTimeField(allow_null=True)
    retired_at = serializers.DateTimeField(allow_null=True)


class UnitRegisterResponseSerializer(serializers.Serializer):
    unit = UnitOutSerializer()
    mqtt_username = serializers.CharField()
    mqtt_password = serializers.CharField()
    claim_code = serializers.CharField()


class UnitListResponseSerializer(serializers.Serializer):
    units = UnitOutSerializer(many=True)
    count = serializers.IntegerField()


class UnitReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class UnitCredentialResponseSerializer(serializers.Serializer):
    unit_id = serializers.CharField()
    mqtt_username = serializers.CharField()
    mqtt_password = serializers.CharField()


class UnitClaimCodeResponseSerializer(serializers.Serializer):
    unit_id = serializers.CharField()
    claim_code = serializers.CharField()


class UnitRetireRequestSerializer(serializers.Serializer):
    reason = serializers.CharField()


class UnitRetireResponseSerializer(serializers.Serializer):
    unit_id = serializers.CharField()
    state = serializers.CharField()
    retired_at = serializers.DateTimeField(allow_null=True)
