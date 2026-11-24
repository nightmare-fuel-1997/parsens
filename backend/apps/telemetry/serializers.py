"""Telemetry REST serializers."""

from __future__ import annotations

from rest_framework import serializers


class MetricTypeOutSerializer(serializers.Serializer):
    metric_key = serializers.CharField()
    display_name = serializers.CharField()
    unit = serializers.CharField()
    value_type = serializers.CharField(allow_null=True)
    is_tier1 = serializers.BooleanField(allow_null=True)
    icon_name = serializers.CharField(allow_null=True)


class TelemetryPointSerializer(serializers.Serializer):
    server_received_ts = serializers.DateTimeField()
    device_ts = serializers.DateTimeField()
    jalali_ts = serializers.CharField()
    slot_id = serializers.IntegerField()
    unit_id = serializers.CharField(allow_null=True)
    metrics = serializers.DictField()
    sensor_errors = serializers.ListField(child=serializers.CharField(), allow_null=True)
    clock_drift = serializers.BooleanField(allow_null=True)


class MetricHourlyOutSerializer(serializers.Serializer):
    bucket_hr = serializers.DateTimeField()
    jalali_bucket = serializers.CharField()
    slot_id = serializers.IntegerField()
    metric_key = serializers.CharField()
    avg_val = serializers.FloatField(allow_null=True)
    min_val = serializers.FloatField(allow_null=True)
    max_val = serializers.FloatField(allow_null=True)
    stddev_val = serializers.FloatField(allow_null=True)
    sample_count = serializers.IntegerField()
    high_variance = serializers.BooleanField(allow_null=True)
