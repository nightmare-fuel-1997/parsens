"""Initial Parsense alerts migration."""

import uuid
import apps.alerts.models
import django.db.models.deletion
import django.db.models.functions.datetime
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("accounts", "0001_initial"),
        ("devices", "0001_initial"),
        ("tenants", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="ThresholdProfile",
            fields=[
                ("id", models.AutoField(primary_key=True, serialize=False)),
                ("name", models.CharField(max_length=150)),
                ("description", models.TextField(blank=True, null=True)),
                ("rules", models.JSONField(default=dict)),
                ("created_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now(), null=True)),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        db_column="created_by",
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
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
                "db_table": "threshold_profiles",
                "indexes": [models.Index(fields=["org"], name="idx_threshold_profiles_org")],
            },
        ),
        migrations.CreateModel(
            name="SlotThreshold",
            fields=[
                ("id", models.AutoField(primary_key=True, serialize=False)),
                ("metric_code", models.CharField(max_length=20)),
                ("min_value", models.FloatField(blank=True, null=True)),
                ("max_value", models.FloatField(blank=True, null=True)),
                ("breach_duration_sec", models.IntegerField(blank=True, null=True)),
                ("hysteresis", models.FloatField(blank=True, null=True)),
                ("severity", models.CharField(default="CRITICAL", max_length=20)),
                ("is_enabled", models.BooleanField(default=True)),
                ("updated_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now(), null=True)),
                (
                    "org",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="+",
                        to="tenants.organization",
                    ),
                ),
                (
                    "profile",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="slot_thresholds",
                        to="alerts.thresholdprofile",
                    ),
                ),
                (
                    "slot",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="thresholds",
                        to="devices.sensorslot",
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        db_column="updated_by",
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "slot_thresholds",
                "indexes": [models.Index(fields=["org", "slot"], name="idx_slot_thresholds_org_slot")],
            },
        ),
        migrations.CreateModel(
            name="AlertInstance",
            fields=[
                ("alert_id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("alert_type", models.CharField(max_length=30)),
                ("metric_code", models.CharField(blank=True, max_length=20, null=True)),
                ("severity", models.CharField(default="CRITICAL", max_length=20)),
                ("status", models.CharField(default="ACTIVE_TIER_1", max_length=20)),
                ("trigger_value", models.FloatField(blank=True, null=True)),
                ("threshold_value", models.FloatField(blank=True, null=True)),
                ("message", models.TextField()),
                ("triggered_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ("escalated_tier2_at", models.DateTimeField(blank=True, null=True)),
                ("escalated_tier3_at", models.DateTimeField(blank=True, null=True)),
                ("acknowledged_at", models.DateTimeField(blank=True, null=True)),
                ("resolved_at", models.DateTimeField(blank=True, null=True)),
                ("resolved_reason", models.CharField(blank=True, max_length=255, null=True)),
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
                        related_name="alerts",
                        to="devices.sensorslot",
                    ),
                ),
            ],
            options={
                "db_table": "alert_instances",
                "indexes": [
                    models.Index(fields=["org", "status", "triggered_at"], name="idx_alerts_org_status"),
                    models.Index(
                        condition=models.Q(("status", "RESOLVED"), _negated=True),
                        fields=["slot", "status"],
                        name="idx_alerts_slot_active",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="AlertAcknowledgement",
            fields=[
                ("id", models.AutoField(primary_key=True, serialize=False)),
                ("acknowledged_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ("note", models.TextField(blank=True, null=True)),
                (
                    "acknowledged_by",
                    models.ForeignKey(
                        db_column="acknowledged_by",
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "alert",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="acknowledgements",
                        to="alerts.alertinstance",
                    ),
                ),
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
                "db_table": "alert_acknowledgements",
                "indexes": [models.Index(fields=["org", "alert"], name="idx_alert_ack_org_alert")],
            },
        ),
        migrations.CreateModel(
            name="MaintenanceMute",
            fields=[
                ("id", models.AutoField(primary_key=True, serialize=False)),
                ("starts_at", models.DateTimeField()),
                ("ends_at", models.DateTimeField()),
                ("reason", models.CharField(max_length=255)),
                ("created_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now(), null=True)),
                (
                    "created_by",
                    models.ForeignKey(
                        db_column="created_by",
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "group",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="maintenance_mutes",
                        to="devices.sensorgroup",
                    ),
                ),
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
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="maintenance_mutes",
                        to="devices.sensorslot",
                    ),
                ),
            ],
            options={
                "db_table": "maintenance_mutes",
                "indexes": [models.Index(fields=["org", "starts_at", "ends_at"], name="idx_maint_mute_org_window")],
            },
        ),
        migrations.CreateModel(
            name="AlertSubscription",
            fields=[
                ("id", models.AutoField(primary_key=True, serialize=False)),
                ("min_severity", models.CharField(default="WARNING", max_length=20)),
                ("channels", models.JSONField(default=apps.alerts.models.default_alert_channels)),
                ("is_enabled", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now(), null=True)),
                (
                    "group",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to="devices.sensorgroup",
                    ),
                ),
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
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to="devices.sensorslot",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="alert_subscriptions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "alert_subscriptions",
                "indexes": [models.Index(fields=["org", "user"], name="idx_alert_subs_org_user")],
            },
        ),
        migrations.AddConstraint(
            model_name="thresholdprofile",
            constraint=models.UniqueConstraint(fields=("org", "name"), name="uq_threshold_profiles_org_name"),
        ),
        migrations.AddConstraint(
            model_name="slotthreshold",
            constraint=models.UniqueConstraint(fields=("slot", "metric_code"), name="uq_slot_thresholds_slot_metric"),
        ),
        migrations.AddConstraint(
            model_name="slotthreshold",
            constraint=models.CheckConstraint(
                check=models.Q(("metric_code__in", ["temp", "humidity", "pressure"])),
                name="ck_slot_thresholds_metric",
            ),
        ),
        migrations.AddConstraint(
            model_name="slotthreshold",
            constraint=models.CheckConstraint(
                check=models.Q(("severity__in", ["WARNING", "CRITICAL"])),
                name="ck_slot_thresholds_severity",
            ),
        ),
        migrations.AddConstraint(
            model_name="alertinstance",
            constraint=models.CheckConstraint(
                check=models.Q(
                    (
                        "alert_type__in",
                        ["THRESHOLD_HIGH", "THRESHOLD_LOW", "VELOCITY_SPIKE", "SENSOR_FAULT", "DEVICE_OFFLINE"],
                    )
                ),
                name="ck_alert_instances_type",
            ),
        ),
        migrations.AddConstraint(
            model_name="alertinstance",
            constraint=models.CheckConstraint(
                check=models.Q(("severity__in", ["WARNING", "CRITICAL", "EMERGENCY"])),
                name="ck_alert_instances_severity",
            ),
        ),
        migrations.AddConstraint(
            model_name="alertinstance",
            constraint=models.CheckConstraint(
                check=models.Q(
                    (
                        "status__in",
                        ["ACTIVE_TIER_1", "ACTIVE_TIER_2", "ACTIVE_TIER_3", "ACKNOWLEDGED", "RESOLVED"],
                    )
                ),
                name="ck_alert_instances_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="alertsubscription",
            constraint=models.CheckConstraint(
                check=models.Q(("min_severity__in", ["WARNING", "CRITICAL", "EMERGENCY"])),
                name="ck_alert_subscriptions_min_sev",
            ),
        ),
    ]
