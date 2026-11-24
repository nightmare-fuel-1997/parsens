"""Seed core environmental metrics (`temp`, `humidity`, `pressure`)."""

from django.db import migrations

METRIC_ROWS = [
    ("temp", "Temperature", "°C", "numeric", True, "thermometer"),
    ("humidity", "Relative Humidity", "%", "numeric", True, "droplet"),
    ("pressure", "Atmospheric Pressure", "hPa", "numeric", False, "gauge"),
]


def _seed_metrics(apps, schema_editor):
    SensorMetricType = apps.get_model("telemetry", "SensorMetricType")
    for key, display_name, unit, vtype, tier1, icon in METRIC_ROWS:
        SensorMetricType.objects.get_or_create(
            metric_key=key,
            defaults={
                "display_name": display_name,
                "unit": unit,
                "value_type": vtype,
                "is_tier1": tier1,
                "icon_name": icon,
            },
        )


class Migration(migrations.Migration):

    dependencies = [
        ("telemetry", "0002_timescale_hypertables"),
    ]

    operations = [
        migrations.RunPython(_seed_metrics, migrations.RunPython.noop),
    ]
