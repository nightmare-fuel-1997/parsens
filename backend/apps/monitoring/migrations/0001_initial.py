"""Initial Parsense monitoring migration."""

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
            name="OrgDailyUsage",
            fields=[
                ("id", models.AutoField(primary_key=True, serialize=False)),
                ("day", models.DateField()),
                ("active_slots", models.IntegerField(default=0)),
                ("telemetry_messages", models.IntegerField(default=0)),
                ("alerts_fired", models.IntegerField(default=0)),
                ("estimated_cost_usd", models.DecimalField(decimal_places=4, default=0, max_digits=10)),
                ("computed_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now(), null=True)),
                (
                    "org",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="+",
                        to="tenants.organization",
                    ),
                ),
            ],
            options={
                "db_table": "org_daily_usage",
                "indexes": [models.Index(fields=["day"], name="idx_org_daily_usage_day")],
            },
        ),
        migrations.CreateModel(
            name="MetricDailyAggregate",
            fields=[
                ("id", models.AutoField(primary_key=True, serialize=False)),
                ("day", models.DateField()),
                ("metric_key", models.CharField(max_length=20)),
                ("avg_val", models.DecimalField(decimal_places=4, max_digits=10, null=True)),
                ("min_val", models.DecimalField(decimal_places=4, max_digits=10, null=True)),
                ("max_val", models.DecimalField(decimal_places=4, max_digits=10, null=True)),
                ("stddev_val", models.DecimalField(decimal_places=4, max_digits=10, null=True)),
                ("sample_count", models.IntegerField(default=0)),
                (
                    "org",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="+",
                        to="tenants.organization",
                    ),
                ),
                (
                    "slot",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="+",
                        to="devices.sensorslot",
                    ),
                ),
            ],
            options={
                "db_table": "metric_daily_aggregates",
                "indexes": [models.Index(fields=["org", "day"], name="idx_metric_daily_org_day")],
            },
        ),
        migrations.CreateModel(
            name="AlertDailyStat",
            fields=[
                ("id", models.AutoField(primary_key=True, serialize=False)),
                ("day", models.DateField()),
                ("total_alerts", models.IntegerField(default=0)),
                ("resolved_alerts", models.IntegerField(default=0)),
                ("avg_ack_seconds", models.IntegerField(blank=True, null=True)),
                ("max_tier", models.IntegerField(default=1)),
                (
                    "org",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="+",
                        to="tenants.organization",
                    ),
                ),
                (
                    "slot",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="+",
                        to="devices.sensorslot",
                    ),
                ),
            ],
            options={
                "db_table": "alert_daily_stats",
            },
        ),
        migrations.CreateModel(
            name="SlotDailyUptime",
            fields=[
                ("id", models.AutoField(primary_key=True, serialize=False)),
                ("day", models.DateField()),
                ("expected_minutes", models.IntegerField(default=1440)),
                ("received_minutes", models.IntegerField(default=0)),
                ("uptime_pct", models.DecimalField(decimal_places=2, default=0, max_digits=6)),
                (
                    "org",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="+",
                        to="tenants.organization",
                    ),
                ),
                (
                    "slot",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="+",
                        to="devices.sensorslot",
                    ),
                ),
            ],
            options={
                "db_table": "slot_daily_uptime",
            },
        ),
        migrations.AddConstraint(
            model_name="orgdailyusage",
            constraint=models.UniqueConstraint(fields=("org", "day"), name="uq_org_daily_usage_org_day"),
        ),
        migrations.AddConstraint(
            model_name="metricdailyaggregate",
            constraint=models.UniqueConstraint(
                fields=("org", "slot", "metric_key", "day"),
                name="uq_metric_daily_agg",
            ),
        ),
        migrations.AddConstraint(
            model_name="alertdailystat",
            constraint=models.UniqueConstraint(fields=("org", "slot", "day"), name="uq_alert_daily_stat"),
        ),
        migrations.AddConstraint(
            model_name="slotdailyuptime",
            constraint=models.UniqueConstraint(fields=("org", "slot", "day"), name="uq_slot_daily_uptime"),
        ),
    ]
