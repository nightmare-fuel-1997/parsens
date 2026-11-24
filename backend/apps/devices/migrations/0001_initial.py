"""Initial Parsense devices migration."""

import apps.devices.models
import django.db.models.deletion
import django.db.models.functions.datetime
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("tenants", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="SensorGroup",
            fields=[
                ("id", models.AutoField(primary_key=True, serialize=False)),
                ("name", models.CharField(max_length=150)),
                ("code", models.CharField(blank=True, max_length=50, null=True)),
                ("description", models.TextField(blank=True, null=True)),
                ("created_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now(), null=True)),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        db_column="created_by",
                        null=True,
                        on_delete=django.db.models.deletion.RESTRICT,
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
                "db_table": "sensor_groups",
                "indexes": [models.Index(fields=["org"], name="idx_sensor_groups_org")],
            },
        ),
        migrations.CreateModel(
            name="DeviceUnit",
            fields=[
                ("unit_id", models.CharField(max_length=100, primary_key=True, serialize=False)),
                ("hardware_id", models.CharField(max_length=100, unique=True)),
                ("claim_code_hash", models.CharField(blank=True, max_length=255, null=True)),
                ("claimed_at", models.DateTimeField(blank=True, null=True)),
                ("model", models.CharField(blank=True, max_length=50, null=True)),
                ("fw_version", models.CharField(blank=True, max_length=50, null=True)),
                ("batch", models.CharField(blank=True, max_length=50, null=True)),
                ("state", models.CharField(default="REGISTERED", max_length=20)),
                ("desired_config_version", models.IntegerField(default=1)),
                ("applied_config_version", models.IntegerField(default=0)),
                ("last_reported_at", models.DateTimeField(blank=True, null=True)),
                ("last_diag", models.JSONField(blank=True, null=True)),
                ("last_diag_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now(), null=True)),
                ("bound_at", models.DateTimeField(blank=True, null=True)),
                ("retired_at", models.DateTimeField(blank=True, null=True)),
                ("notes", models.TextField(blank=True, null=True)),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        db_column="created_by",
                        null=True,
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "device_units",
                "indexes": [models.Index(fields=["state"], name="idx_device_units_state")],
            },
        ),
        migrations.CreateModel(
            name="SensorSlot",
            fields=[
                ("id", models.AutoField(primary_key=True, serialize=False)),
                ("name", models.CharField(max_length=150)),
                ("code", models.CharField(blank=True, max_length=50, null=True)),
                ("location_note", models.CharField(blank=True, max_length=255, null=True)),
                ("provisioning_status", models.CharField(default="PENDING_INSTALLATION", max_length=30)),
                ("previous_provisioning_status", models.CharField(blank=True, max_length=30, null=True)),
                ("supported_metrics", models.JSONField(default=apps.devices.models.default_supported_metrics)),
                ("roc_config", models.JSONField(blank=True, null=True)),
                ("report_interval_sec", models.IntegerField(default=60)),
                ("created_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now(), null=True)),
                (
                    "active_unit",
                    models.OneToOneField(
                        blank=True,
                        db_column="active_unit_id",
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="active_slot",
                        to="devices.deviceunit",
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        db_column="created_by",
                        null=True,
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
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="slots",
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
            ],
            options={
                "db_table": "sensor_slots",
                "indexes": [
                    models.Index(fields=["org", "group"], name="idx_sensor_slots_org_group"),
                    models.Index(fields=["org", "provisioning_status"], name="idx_sensor_slots_org_prov"),
                ],
            },
        ),
        migrations.CreateModel(
            name="SensorHardwareHistory",
            fields=[
                ("id", models.AutoField(primary_key=True, serialize=False)),
                ("hardware_id", models.CharField(max_length=100)),
                ("installed_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ("removed_at", models.DateTimeField(blank=True, null=True)),
                ("replace_reason", models.CharField(blank=True, max_length=255, null=True)),
                (
                    "installed_by",
                    models.ForeignKey(
                        blank=True,
                        db_column="installed_by",
                        null=True,
                        on_delete=django.db.models.deletion.RESTRICT,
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
                (
                    "removed_by",
                    models.ForeignKey(
                        blank=True,
                        db_column="removed_by",
                        null=True,
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "slot",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="hardware_history",
                        to="devices.sensorslot",
                    ),
                ),
                (
                    "unit",
                    models.ForeignKey(
                        db_column="unit_id",
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="slot_history",
                        to="devices.deviceunit",
                    ),
                ),
            ],
            options={
                "db_table": "sensor_hardware_history",
                "indexes": [
                    models.Index(
                        condition=models.Q(("removed_at__isnull", True)),
                        fields=["slot"],
                        name="idx_active_slot_hw",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="DevicePhoto",
            fields=[
                ("id", models.AutoField(primary_key=True, serialize=False)),
                ("uploaded_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now(), null=True)),
                ("file_url", models.CharField(max_length=500)),
                ("description", models.CharField(blank=True, max_length=255, null=True)),
                ("is_primary", models.BooleanField(default=False)),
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
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="photos",
                        to="devices.sensorslot",
                    ),
                ),
                (
                    "uploaded_by",
                    models.ForeignKey(
                        db_column="uploaded_by",
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "device_photos",
                "indexes": [models.Index(fields=["org", "slot"], name="idx_device_photos_org_slot")],
            },
        ),
        migrations.AddConstraint(
            model_name="sensorgroup",
            constraint=models.UniqueConstraint(fields=("org", "name"), name="uq_sensor_groups_org_name"),
        ),
        migrations.AddConstraint(
            model_name="deviceunit",
            constraint=models.CheckConstraint(
                check=models.Q(("state__in", ["REGISTERED", "BOUND", "RETIRED", "REVOKED"])),
                name="ck_device_units_state",
            ),
        ),
        migrations.AddConstraint(
            model_name="sensorslot",
            constraint=models.UniqueConstraint(fields=("org", "name"), name="uq_sensor_slots_org_name"),
        ),
        migrations.AddConstraint(
            model_name="sensorslot",
            constraint=models.CheckConstraint(
                check=models.Q(
                    ("provisioning_status__in", ["PENDING_INSTALLATION", "PROVISIONED", "SUSPENDED", "DECOMMISSIONED"])
                ),
                name="ck_sensor_slots_prov_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="devicephoto",
            constraint=models.UniqueConstraint(
                condition=models.Q(("is_primary", True)),
                fields=("slot",),
                name="uq_device_photos_slot_primary",
            ),
        ),
    ]
