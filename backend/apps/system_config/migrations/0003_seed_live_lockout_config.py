"""Seed Auto-RoC consecutive LIVE_LOCKOUT warning tunables idempotently."""

from django.db import migrations

SEED_ROWS = [
    (
        "live_lockout_consecutive_threshold",
        "2",
        "Consecutive Auto-RoC max_s lockouts required before firing LIVE_LOCKOUT WARNING",
    ),
    (
        "live_lockout_notify_cooldown_sec",
        "3600",
        "Minimum seconds between LIVE_LOCKOUT warning notifications per slot",
    ),
    (
        "live_lockout_streak_ttl_sec",
        "14400",
        "Redis TTL in seconds for tracking consecutive Auto-RoC lockouts per slot",
    ),
]

SQL = (
    "INSERT INTO system_configuration (key, value, description) VALUES\n  "
    + ",\n  ".join(
        f"('{k}', '{v}', '{d.replace(chr(39), chr(39)*2)}')"
        for k, v, d in SEED_ROWS
    )
    + "\nON CONFLICT (key) DO NOTHING;"
)


def _seed_python(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        return
    SystemConfiguration = apps.get_model("system_config", "SystemConfiguration")
    for k, v, d in SEED_ROWS:
        SystemConfiguration.objects.get_or_create(key=k, defaults={"value": v, "description": d})


class Migration(migrations.Migration):
    dependencies = [
        ("system_config", "0002_seed_configuration"),
    ]

    operations = [
        migrations.RunSQL(sql=SQL, reverse_sql=migrations.RunSQL.noop),
        migrations.RunPython(_seed_python, migrations.RunPython.noop),
    ]
