"""Initial Parsense telemetry migration (SensorMetricType + unmanaged state definitions)."""

import django.db.models.deletion
import django.db.models.functions.datetime
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("devices", "0001_initial"),
        ("tenants", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="SensorMetricType",
            fields=[
                ("metric_key", models.CharField(max_length=20, primary_key=True, serialize=False)),
                ("display_name", models.CharField(max_length=100)),
                ("unit", models.CharField(max_length=20)),
                ("value_type", models.CharField(default="numeric", max_length=20, null=True)),
                ("is_tier1", models.BooleanField(default=False, null=True)),
                ("icon_name", models.CharField(max_length=50, null=True)),
            ],
            options={
                "db_table": "sensor_metric_types",
            },
        ),
        migrations.CreateModel(
            name="SensorTelemetry",
            fields=[
                (
                    "server_received_ts",
                    models.DateTimeField(
                        db_default=django.db.models.functions.datetime.Now(),
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("device_ts", models.DateTimeField()),
                ("unit_id", models.CharField(blank=True, max_length=100, null=True)),
                ("metrics", models.JSONField(default=dict)),
                ("sensor_errors", models.JSONField(blank=True, default=list, null=True)),
                ("clock_drift", models.BooleanField(default=False, null=True)),
                (
                    "org",
                    models.ForeignKey(
                        db_column="org_id",
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="+",
                        to="tenants.organization",
                    ),
                ),
                (
                    "slot",
                    models.ForeignKey(
                        db_column="slot_id",
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="+",
                        to="devices.sensorslot",
                    ),
                ),
            ],
            options={
                "db_table": "sensor_telemetry",
                "managed": False,
            },
        ),
        migrations.CreateModel(
            name="MetricHourlyAggregate",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("bucket_hr", models.DateTimeField()),
                ("org_id", models.UUIDField()),
                ("slot_id", models.IntegerField()),
                ("avg_val", models.DecimalField(decimal_places=4, max_digits=10, null=True)),
                ("min_val", models.DecimalField(decimal_places=4, max_digits=10, null=True)),
                ("max_val", models.DecimalField(decimal_places=4, max_digits=10, null=True)),
                ("stddev_val", models.DecimalField(decimal_places=4, max_digits=10, null=True)),
                ("sample_count", models.IntegerField(default=0)),
                ("high_variance", models.BooleanField(editable=False, null=True)),
                (
                    "metric",
                    models.ForeignKey(
                        db_column="metric_key",
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="+",
                        to="telemetry.sensormetrictype",
                    ),
                ),
            ],
            options={
                "db_table": "metric_hourly_aggregates",
                "managed": False,
            },
        ),
    ]
