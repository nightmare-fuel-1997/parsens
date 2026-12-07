"""Remove redundant SET_ROC action from DeviceCommand check constraint."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("provisioning", "0001_initial"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="devicecommand",
            name="ck_device_commands_action",
        ),
        migrations.AddConstraint(
            model_name="devicecommand",
            constraint=models.CheckConstraint(
                check=models.Q(
                    ("action__in", ["PROVISION", "DIAG", "REBOOT", "REFRESH_CFG"])
                ),
                name="ck_device_commands_action",
            ),
        ),
    ]
