"""Seed default Parsense tunable constants idempotently."""

from django.db import migrations

SEED_ROWS = [
    ("report_interval_sec", "60", "Default 1-minute telemetry interval advertised in desired config"),
    ("dedup_window_sec", "90000", "MQTT telemetry deduplication TTL in seconds (> 24h session expiry)"),
    ("telemetry_insert_batch_size", "500", "Max stream entries inserted per Celery realtime batch"),
    ("realtime_dlq_after_deliveries", "5", "Poison message quarantine threshold"),
    ("sensor_status_ttl_sec", "180", "Seconds before missing telemetry triggers LOS watchdog evaluation"),
    ("los_watchdog_interval_sec", "60", "LOS watchdog sweep cadence in seconds"),
    ("los_suppress_after_redis_restart_min", "10", "LOS suppression window after Redis cold restart (minutes)"),
    ("breach_duration_sec", "300", "Sustained out-of-bounds breach duration before firing alert"),
    ("hysteresis_buffer_units", "0.5", "Hysteresis margin to clear an active threshold breach"),
    ("temp_velocity_delta_60s", "5.0", "60s temperature delta triggering velocity alert (C)"),
    ("humidity_velocity_delta_60s", "15.0", "60s humidity delta triggering velocity alert (%)"),
    ("pressure_velocity_delta_60s", "5.0", "60s pressure delta triggering velocity alert (hPa)"),
    ("single_slot_spike_grace_sec", "55", "60s lighter-test smart grace (55s handles 4G jitter on 1-min cadence)"),
    ("alert_acknowledgement_pause_minutes", "15", "Minutes escalation pauses after acknowledgement"),
    ("escalation_tier2_min", "15", "Minutes before unacknowledged Tier-1 escalates to Tier-2"),
    ("escalation_tier3_min", "30", "Minutes before unacknowledged Tier-2 escalates to Tier-3 (owner)"),
    ("metric_autodiscover_min_windows", "3", "Valid windows required to auto-discover optional pressure sensor"),
    ("clock_drift_max_skew_sec", "600", "Max allowed skew between device ts and server ts before clamping"),
    ("ws_max_connections_per_user", "5", "Concurrent WebSocket limit per user"),
    ("otp_ttl_sec", "180", "OTP code validity TTL in seconds"),
    ("otp_max_attempts", "5", "Max failed OTP verification attempts before challenge invalidation"),
    ("mqtt_max_packet_bytes", "1024", "Server outbound MQTT packet hard ceiling (safety margin under 1.5 KB)"),
    ("cmd_timeout_ttl_sec", "300", "Default device command expiration TTL in seconds"),
    ("dlq_alert_threshold", "100", "DLQ depth threshold for operator alerting"),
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
        ("system_config", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(sql=SQL, reverse_sql=migrations.RunSQL.noop),
        migrations.RunPython(_seed_python, migrations.RunPython.noop),
    ]
