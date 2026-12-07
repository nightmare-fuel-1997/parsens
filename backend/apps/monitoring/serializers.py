"""Monitoring serializers (health, hardware time, public status page)."""

from __future__ import annotations

from rest_framework import serializers


class HealthResponseSerializer(serializers.Serializer):
    status = serializers.CharField()
    db = serializers.CharField()
    redis = serializers.CharField()
    timestamp = serializers.DateTimeField()


class HardwareTimeResponseSerializer(serializers.Serializer):
    ts = serializers.IntegerField()
    iso = serializers.DateTimeField()


class StatusPageResponseSerializer(serializers.Serializer):
    status = serializers.CharField()
    version = serializers.CharField()
    components = serializers.DictField()
    timestamp = serializers.DateTimeField()


class ClientErrorReportSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(
        choices=[
            "react_error_boundary",
            "window_error",
            "unhandled_rejection",
            "api_error",
            "network_error",
            "custom",
        ]
    )
    name = serializers.CharField(max_length=120, required=False, allow_blank=True, default="Error")
    message = serializers.CharField(max_length=1000)
    stack = serializers.CharField(max_length=6000, required=False, allow_blank=True, default="")
    component_stack = serializers.CharField(
        max_length=4000, required=False, allow_blank=True, default=""
    )
    url = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")
    route = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    request_id = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    http_status = serializers.IntegerField(required=False, allow_null=True, default=None)
    api_path = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    api_method = serializers.CharField(max_length=16, required=False, allow_blank=True, default="")
    release = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    viewport = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    breadcrumbs = serializers.ListField(
        child=serializers.DictField(),
        required=False,
        default=list,
        max_length=10,
    )


class ClientErrorAcceptedSerializer(serializers.Serializer):
    accepted = serializers.BooleanField()
    fingerprint = serializers.CharField()
