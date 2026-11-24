-- =============================================================================
-- initdb/02_rls.sql — ENABLE + FORCE + tenant_isolation policy over EVERY
-- org-scoped table in Parsense v1.0.
--
-- Globals deliberately WITHOUT RLS (no org_id):
--   accounts_user, platform_staff_mfa, user_sessions,
--   device_units, sensor_metric_types, system_configuration,
--   mqtt_device_credentials, mqtt_acl_rules, platform_audit_logs
-- Hypertables:
--   metric_hourly_aggregates gets FORCE RLS in telemetry/0002_timescale_hypertables.py
--   sensor_telemetry is C-11 compressed-exempt (isolated via TenantSafeTelemetryManager)
-- =============================================================================

DO $$
DECLARE
  t text;
  tenant_tables text[] := ARRAY[
    -- Tenancy / Access
    'organizations',
    'org_members',
    'account_role_scopes',
    -- Devices / Topology
    'sensor_groups',
    'sensor_slots',
    'sensor_hardware_history',
    'device_photos',
    -- Provisioning / Commands
    'installation_requests',
    'installation_jobs',
    'device_commands',
    -- Alerts / Thresholds
    'threshold_profiles',
    'slot_thresholds',
    'alert_instances',
    'alert_acknowledgements',
    'maintenance_mutes',
    'alert_subscriptions',
    -- Auditing
    'account_activity_logs',
    -- Monitoring / Daily Aggregates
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

-- Minimal SELECT-only exemption for EMQX authn JOIN on sensor_slots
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

-- Minimal SELECT-only exemption for login/refresh/org-switch membership lookup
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
