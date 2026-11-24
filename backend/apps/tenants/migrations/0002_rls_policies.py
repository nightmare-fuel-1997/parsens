"""Apply PostgreSQL role grants & FORCE RLS tenant_isolation policies across Parsense tables."""

from __future__ import annotations

import os
from pathlib import Path

from django.db import migrations

EMBEDDED_ROLES_SQL = """
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'parsense_owner') THEN
    CREATE ROLE parsense_owner LOGIN;
  END IF;
  IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'parsense_app') THEN
    CREATE ROLE parsense_app LOGIN;
  END IF;
  IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'parsense_admin') THEN
    CREATE ROLE parsense_admin LOGIN BYPASSRLS;
  END IF;
  IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'emqx_auth') THEN
    CREATE ROLE emqx_auth LOGIN;
  END IF;
  IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'parsense_exporter') THEN
    CREATE ROLE parsense_exporter LOGIN;
  END IF;
END
$$;

GRANT pg_monitor TO parsense_exporter;
GRANT USAGE ON SCHEMA public TO parsense_app, emqx_auth, parsense_exporter;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO parsense_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO parsense_app;

DO $$
BEGIN
  IF to_regclass('public.mqtt_device_credentials') IS NOT NULL THEN
    GRANT SELECT ON mqtt_device_credentials TO emqx_auth;
  END IF;
  IF to_regclass('public.mqtt_acl_rules') IS NOT NULL THEN
    GRANT SELECT ON mqtt_acl_rules TO emqx_auth;
  END IF;
  IF to_regclass('public.device_units') IS NOT NULL THEN
    GRANT SELECT ON device_units TO emqx_auth;
  END IF;
  IF to_regclass('public.sensor_slots') IS NOT NULL THEN
    GRANT SELECT ON sensor_slots TO emqx_auth;
  END IF;
END
$$;
"""

EMBEDDED_RLS_SQL = """
DO $$
DECLARE
  t text;
  tenant_tables text[] := ARRAY[
    'organizations',
    'org_members',
    'account_role_scopes',
    'sensor_groups',
    'sensor_slots',
    'sensor_hardware_history',
    'device_photos',
    'installation_requests',
    'installation_jobs',
    'device_commands',
    'threshold_profiles',
    'slot_thresholds',
    'alert_instances',
    'alert_acknowledgements',
    'maintenance_mutes',
    'alert_subscriptions',
    'account_activity_logs',
    'org_daily_usage',
    'metric_daily_aggregates',
    'alert_daily_stats',
    'slot_daily_uptime'
  ];
BEGIN
  FOREACH t IN ARRAY tenant_tables LOOP
    IF to_regclass(format('public.%I', t)) IS NOT NULL THEN
      EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
      EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
      EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
      EXECUTE format(
        'CREATE POLICY tenant_isolation ON %I '
        'USING (org_id = NULLIF(current_setting(''app.current_org_id'', true), '''')::UUID) '
        'WITH CHECK (org_id = current_setting(''app.current_org_id'', true)::UUID)',
        t
      );
    END IF;
  END LOOP;
END
$$;

DO $$
BEGIN
  IF to_regclass('public.sensor_slots') IS NOT NULL THEN
    DROP POLICY IF EXISTS emqx_auth_read ON sensor_slots;
    CREATE POLICY emqx_auth_read ON sensor_slots
        FOR SELECT TO emqx_auth
        USING (true);
  END IF;
END
$$;

DO $$
BEGIN
  IF to_regclass('public.org_members') IS NOT NULL THEN
    DROP POLICY IF EXISTS org_members_self_lookup ON org_members;
    CREATE POLICY org_members_self_lookup ON org_members
        FOR SELECT TO parsense_app
        USING ("user" = NULLIF(current_setting('app.current_user_id', true), '')::integer);
  END IF;
END
$$;
"""


def _resolve_sql(filename: str, fallback: str) -> str:
    env_dir = os.environ.get("PARSENSE_INITDB_DIR")
    candidates = []
    if env_dir:
        candidates.append(Path(env_dir) / filename)
    candidates.append(Path(__file__).resolve().parents[4] / "initdb" / filename)
    for path in candidates:
        if path.is_file():
            return path.read_text(encoding="utf-8")
    return fallback


def _apply_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    roles_sql = _resolve_sql("01_roles.sql", EMBEDDED_ROLES_SQL)
    rls_sql = _resolve_sql("02_rls.sql", EMBEDDED_RLS_SQL)
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(roles_sql)
        cursor.execute(rls_sql)


class Migration(migrations.Migration):

    dependencies = [
        ("tenants", "0001_initial"),
        ("accounts", "0002_accountrolescope_and_system_user"),
        ("devices", "0001_initial"),
        ("provisioning", "0001_initial"),
        ("alerts", "0001_initial"),
        ("auditing", "0001_initial"),
        ("monitoring", "0001_initial"),
        ("mqtt_auth", "0001_initial"),
        ("telemetry", "0002_timescale_hypertables"),
    ]

    operations = [
        migrations.RunPython(_apply_rls, migrations.RunPython.noop),
    ]
