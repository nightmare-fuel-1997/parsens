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


class SlotTelemetrySummaryEntrySerializer(serializers.Serializer):
    latest = TelemetryPointSerializer(allow_null=True)
    series = TelemetryPointSerializer(many=True)


class SlotsTelemetrySummaryOutSerializer(serializers.Serializer):
    items = serializers.DictField(child=SlotTelemetrySummaryEntrySerializer())


class ReportDayOutSerializer(serializers.Serializer):
    label = serializers.CharField()
    min = serializers.FloatField(allow_null=True)
    avg = serializers.FloatField(allow_null=True)
    max = serializers.FloatField(allow_null=True)
    alerts = serializers.IntegerField()


class ReportSlotRowOutSerializer(serializers.Serializer):
    slot_id = serializers.IntegerField()
    slot_name = serializers.CharField()
    slot_code = serializers.CharField(allow_null=True)
    group_id = serializers.IntegerField(allow_null=True)
    avg = serializers.FloatField(allow_null=True)
    min = serializers.FloatField(allow_null=True)
    max = serializers.FloatField(allow_null=True)
    out_of_range_min = serializers.IntegerField()
    alert_count = serializers.IntegerField()
    completeness_pct = serializers.FloatField()


class ReportKpisOutSerializer(serializers.Serializer):
    avg = serializers.FloatField(allow_null=True)
    min = serializers.FloatField(allow_null=True)
    max = serializers.FloatField(allow_null=True)
    alerts = serializers.IntegerField()


class TelemetryReportSummaryOutSerializer(serializers.Serializer):
    span_label = serializers.CharField()
    start_iso = serializers.CharField()
    threshold_value = serializers.FloatField(allow_null=True)
    kpis = ReportKpisOutSerializer()
    days = ReportDayOutSerializer(many=True)
    slots = ReportSlotRowOutSerializer(many=True)
