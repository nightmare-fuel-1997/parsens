"""Create unmanaged sensor_telemetry & metric_hourly_aggregates tables + Timescale policies."""

from django.db import migrations

PG_FORWARD_SQL = """
CREATE TABLE IF NOT EXISTS sensor_telemetry (
    server_received_ts TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    device_ts TIMESTAMPTZ NOT NULL,
    org_id UUID NOT NULL REFERENCES organizations(org_id) ON DELETE RESTRICT,
    slot_id INTEGER NOT NULL REFERENCES sensor_slots(id) ON DELETE RESTRICT,
    unit_id VARCHAR(100),
    metrics JSONB NOT NULL DEFAULT '{}'::jsonb,
    sensor_errors JSONB DEFAULT '[]'::jsonb,
    clock_drift BOOLEAN DEFAULT FALSE,
    UNIQUE (server_received_ts, slot_id, org_id)
);

CREATE INDEX IF NOT EXISTS idx_sensor_telemetry_org_slot_ts
    ON sensor_telemetry (org_id, slot_id, server_received_ts DESC);

CREATE TABLE IF NOT EXISTS metric_hourly_aggregates (
    id BIGSERIAL NOT NULL,
    bucket_hr TIMESTAMPTZ NOT NULL,
    org_id UUID NOT NULL,
    slot_id INTEGER NOT NULL,
    metric_key VARCHAR(20) NOT NULL REFERENCES sensor_metric_types(metric_key) ON DELETE RESTRICT,
    avg_val NUMERIC(10, 4),
    min_val NUMERIC(10, 4),
    max_val NUMERIC(10, 4),
    stddev_val NUMERIC(10, 4),
    sample_count INTEGER NOT NULL DEFAULT 0,
    high_variance BOOLEAN GENERATED ALWAYS AS (
        CASE WHEN avg_val IS NOT NULL AND avg_val <> 0 AND stddev_val IS NOT NULL
             THEN stddev_val > (0.15 * ABS(avg_val))
             ELSE FALSE
        END
    ) STORED,
    UNIQUE (bucket_hr, org_id, slot_id, metric_key)
);

ALTER TABLE metric_hourly_aggregates ENABLE ROW LEVEL SECURITY;
ALTER TABLE metric_hourly_aggregates FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS tenant_isolation ON metric_hourly_aggregates;
CREATE POLICY tenant_isolation ON metric_hourly_aggregates
    USING (org_id = NULLIF(current_setting('app.current_org_id', true), '')::UUID)
    WITH CHECK (org_id = current_setting('app.current_org_id', true)::UUID);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'timescaledb') THEN
        CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE;

        PERFORM create_hypertable(
            'sensor_telemetry',
            'server_received_ts',
            chunk_time_interval => INTERVAL '7 days',
            if_not_exists => TRUE
        );

        ALTER TABLE sensor_telemetry SET (
            timescaledb.compress,
            timescaledb.compress_segmentby = 'org_id, slot_id',
            timescaledb.compress_orderby = 'server_received_ts DESC'
        );

        PERFORM add_compression_policy('sensor_telemetry', INTERVAL '90 days', if_not_exists => TRUE);
        PERFORM add_retention_policy('sensor_telemetry', INTERVAL '180 days', if_not_exists => TRUE);

        PERFORM create_hypertable(
            'metric_hourly_aggregates',
            'bucket_hr',
            chunk_time_interval => INTERVAL '30 days',
            if_not_exists => TRUE
        );
    END IF;

    IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'parsense_app') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON sensor_telemetry TO parsense_app;
        GRANT SELECT, INSERT, UPDATE, DELETE ON metric_hourly_aggregates TO parsense_app;
        GRANT USAGE, SELECT ON SEQUENCE metric_hourly_aggregates_id_seq TO parsense_app;
    END IF;
END
$$;
"""

PG_REVERSE_SQL = """
DROP TABLE IF EXISTS metric_hourly_aggregates CASCADE;
DROP TABLE IF EXISTS sensor_telemetry CASCADE;
"""


def _forward_dispatch(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(PG_FORWARD_SQL)


def _reverse_dispatch(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        with schema_editor.connection.cursor() as cursor:
            cursor.execute(PG_REVERSE_SQL)


class Migration(migrations.Migration):

    dependencies = [
        ("telemetry", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(_forward_dispatch, _reverse_dispatch),
    ]
