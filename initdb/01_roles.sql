-- =============================================================================
-- initdb/01_roles.sql — Five database roles for Parsense v1.0
--
--   parsense_owner     migration/DDL only — NEVER an app login target
--   parsense_app       Django (daphne + celery + subscriber) — DML only, subject to FORCE RLS
--   parsense_admin     BYPASSRLS platform admin/maintenance path
--   emqx_auth          EMQX: SELECT on credentials/acl/device_units/sensor_slots ONLY
--   parsense_exporter  postgres-exporter monitoring: pg_monitor, no data DML
-- =============================================================================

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
  IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'parsense_bypass') THEN
    CREATE ROLE parsense_bypass LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE BYPASSRLS;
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

GRANT USAGE ON SCHEMA public TO parsense_app, parsense_bypass, emqx_auth, parsense_exporter;

ALTER DEFAULT PRIVILEGES IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO parsense_app, parsense_bypass;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO parsense_app, parsense_bypass;

-- Grant DML on any existing tables/sequences (safe when run inside migrate).
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO parsense_app, parsense_bypass;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO parsense_app, parsense_bypass;

-- EMQX reader: SELECT on exactly the four authn/authz tables.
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
