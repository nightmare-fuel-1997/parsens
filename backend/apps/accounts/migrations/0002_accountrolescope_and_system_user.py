"""Add AccountRoleScope (referencing SensorGroup/SensorSlot) and seed system@parsense user."""

import django.db.models.deletion
import django.db.models.functions.comparison
import django.db.models.functions.datetime
from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.db import migrations, models


def _create_system_user(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    User.objects.get_or_create(
        username="system@parsense",
        defaults={
            "email": "system@parsense.invalid",
            "first_name": "System",
            "last_name": "Automation",
            "password": make_password(None),
            "is_active": False,
            "is_staff": False,
            "is_superuser": False,
            "is_platform_staff": False,
        },
    )


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0001_initial"),
        ("devices", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="AccountRoleScope",
            fields=[
                ("id", models.AutoField(primary_key=True, serialize=False)),
                ("role", models.CharField(max_length=50)),
                ("assigned_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now(), null=True)),
                (
                    "group",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.RESTRICT,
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
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="+",
                        to="devices.sensorslot",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        db_column="user",
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "account_role_scopes",
                "indexes": [models.Index(fields=["org", "user"], name="idx_role_scopes_org_user")],
            },
        ),
        migrations.AddConstraint(
            model_name="accountrolescope",
            constraint=models.CheckConstraint(
                check=models.Q(("role__in", ["owner", "operator", "viewer"])),
                name="ck_account_role_scopes_role",
            ),
        ),
        migrations.AddConstraint(
            model_name="accountrolescope",
            constraint=models.UniqueConstraint(
                django.db.models.functions.comparison.Coalesce(models.F("group"), models.Value(-1)),
                django.db.models.functions.comparison.Coalesce(models.F("slot"), models.Value(-1)),
                models.F("org"),
                models.F("user"),
                models.F("role"),
                name="uq_account_role_scopes_scope",
            ),
        ),
        migrations.RunPython(_create_system_user, migrations.RunPython.noop),
    ]
