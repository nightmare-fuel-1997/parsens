"""Initial Parsense provisioning migration."""

import uuid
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
            name="InstallationRequest",
            fields=[
                ("id", models.AutoField(primary_key=True, serialize=False)),
                ("requested_slot_count", models.IntegerField(default=1)),
                ("notes", models.TextField(blank=True, null=True)),
                ("status", models.CharField(default="PENDING", max_length=20)),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("rejection_reason", models.TextField(blank=True, null=True)),
                ("created_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now(), null=True)),
                (
                    "org",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="+",
                        to="tenants.organization",
                    ),
                ),
                (
                    "requested_by",
                    models.ForeignKey(
                        db_column="requested_by",
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "reviewed_by",
                    models.ForeignKey(
                        blank=True,
                        db_column="reviewed_by",
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "installation_requests",
                "indexes": [models.Index(fields=["org", "status"], name="idx_inst_req_org_status")],
            },
        ),
        migrations.CreateModel(
            name="InstallationJob",
            fields=[
                ("id", models.AutoField(primary_key=True, serialize=False)),
                ("status", models.CharField(default="ASSIGNED", max_length=20)),
                ("slots_bound_count", models.IntegerField(default=0)),
                ("notes", models.TextField(blank=True, null=True)),
                ("created_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now(), null=True)),
                ("completed_at", models.DateTimeField(blank=True, null=True)),
                (
                    "assigned_installer",
                    models.ForeignKey(
                        db_column="assigned_installer",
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
                    "request",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="jobs",
                        to="provisioning.installationrequest",
                    ),
                ),
            ],
            options={
                "db_table": "installation_jobs",
                "indexes": [
                    models.Index(fields=["org", "status"], name="idx_inst_jobs_org_status"),
                    models.Index(fields=["assigned_installer", "status"], name="idx_inst_jobs_installer"),
                ],
            },
        ),
        migrations.CreateModel(
            name="DeviceCommand",
            fields=[
                ("command_id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("action", models.CharField(max_length=30)),
                ("params", models.JSONField(default=dict)),
                ("status", models.CharField(default="SENT", max_length=20)),
                ("result", models.JSONField(blank=True, null=True)),
                ("error_detail", models.TextField(blank=True, null=True)),
                ("created_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now(), null=True)),
                ("ack_at", models.DateTimeField(blank=True, null=True)),
                ("completed_at", models.DateTimeField(blank=True, null=True)),
                ("expires_at", models.DateTimeField()),
                ("legal_hold", models.BooleanField(default=False)),
                (
                    "issued_by",
                    models.ForeignKey(
                        blank=True,
                        db_column="issued_by",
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
                (
                    "slot",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="commands",
                        to="devices.sensorslot",
                    ),
                ),
                (
                    "unit",
                    models.ForeignKey(
                        db_column="unit_id",
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="commands",
                        to="devices.deviceunit",
                    ),
                ),
            ],
            options={
                "db_table": "device_commands",
                "indexes": [
                    models.Index(
                        condition=models.Q(("status__in", ["SENT", "ACK"])),
                        fields=["status", "expires_at"],
                        name="idx_device_cmd_pending",
                    ),
                    models.Index(fields=["org", "slot", "created_at"], name="idx_device_cmd_slot"),
                ],
            },
        ),
        migrations.AddConstraint(
            model_name="installationrequest",
            constraint=models.CheckConstraint(
                check=models.Q(("status__in", ["PENDING", "APPROVED", "REJECTED", "COMPLETED"])),
                name="ck_installation_requests_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="installationjob",
            constraint=models.CheckConstraint(
                check=models.Q(("status__in", ["ASSIGNED", "IN_PROGRESS", "SUBMITTED", "COMPLETED", "CANCELLED"])),
                name="ck_installation_jobs_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="devicecommand",
            constraint=models.CheckConstraint(
                check=models.Q(("action__in", ["PROVISION", "DIAG", "REBOOT", "REFRESH_CFG", "SET_ROC"])),
                name="ck_device_commands_action",
            ),
        ),
        migrations.AddConstraint(
            model_name="devicecommand",
            constraint=models.CheckConstraint(
                check=models.Q(("status__in", ["SENT", "ACK", "SUCCESS", "FAILED", "EXPIRED", "TIMED_OUT"])),
                name="ck_device_commands_status",
            ),
        ),
    ]
