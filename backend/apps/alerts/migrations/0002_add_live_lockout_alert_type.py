"""Add LIVE_LOCKOUT alert type to AlertInstance check constraint."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("alerts", "0001_initial"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="alertinstance",
            name="ck_alert_instances_type",
        ),
        migrations.AddConstraint(
            model_name="alertinstance",
            constraint=models.CheckConstraint(
                check=models.Q(
                    (
                        "alert_type__in",
                        [
                            "THRESHOLD_HIGH",
                            "THRESHOLD_LOW",
                            "VELOCITY_SPIKE",
                            "SENSOR_FAULT",
                            "DEVICE_OFFLINE",
                            "LIVE_LOCKOUT",
                        ],
                    )
                ),
                name="ck_alert_instances_type",
            ),
        ),
    ]
