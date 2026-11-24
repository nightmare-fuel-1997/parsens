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
