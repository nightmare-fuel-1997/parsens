#!/usr/bin/env bash
# M7-03 bootstrap — the post-migrate steps a fresh production data volume needs
# (run ONCE, after `manage.py migrate`, before `up -d` of the app services):
#
#   1. Role passwords: initdb/01_roles.sql creates emqx_auth and
#      parsense_exporter LOGIN with NO password (it cannot know the .env) —
#      set them from the hardened .env here.
#   2. Table grants: migrations create the tables AFTER initdb ran, so the
#      default-privilege grants in 01_roles.sql never covered them (the same
#      drift the CI conftest fixed for test DBs). Grant now:
#        - emqx_auth: SELECT on the mqtt tables (broker authn/authorizer reads)
#        - parsense_app: full DML on all tables + sequences (the request role)
#   3. Subscriber tier credentials (AU-SUBSCRIBER-N2): the N>=2 topology cannot
#      connect through the postgresql authn chain without its service accounts.

set -euo pipefail
cd "$(dirname "$0")/.."
source .env

# Which compose override to layer on prod.yml -- environment-specific, so it is
# selected here instead of hardcoded to one host:
#   VPS / server        : COMPOSE_OVERRIDE="-f docker-compose.vps.yml"       (default)
#   laptop rehearsal    : COMPOSE_OVERRIDE="-f docker-compose.rehearsal.yml"
# docker-compose.rehearsal.yml publishes loopback ports and adds MinIO; it must
# NEVER be used on the VPS.
COMPOSE_OVERRIDE="${COMPOSE_OVERRIDE:--f docker-compose.vps.yml}"
COMPOSE="docker compose -p parsense -f docker-compose.prod.yml $COMPOSE_OVERRIDE"
PSQL="$COMPOSE exec -T postgres psql -U $POSTGRES_ADMIN_USER -d $DATABASE_NAME -v ON_ERROR_STOP=1"

BYPASS_USER="${DATABASE_BYPASS_USER:-parsense_bypass}"
BYPASS_PASSWORD="${DATABASE_BYPASS_PASSWORD:-$POSTGRES_ADMIN_PASSWORD}"

echo "== 1. ensure non-superuser bypass role & passwords (parameterized psql)"
$PSQL <<'SQL'
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'parsense_bypass') THEN
    CREATE ROLE parsense_bypass LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE BYPASSRLS;
  END IF;
END
$$;
SQL
$PSQL \
  -v app_pw="$DATABASE_PASSWORD" \
  -v bypass_role="$BYPASS_USER" \
  -v bypass_pw="$BYPASS_PASSWORD" \
  -v emqx_pw="$EMQX_DB_PASSWORD" \
  -v exp_pw="$POSTGRES_EXPORTER_PASSWORD" <<'SQL'
SELECT format('ALTER ROLE parsense_app WITH PASSWORD %L', :'app_pw') \gexec
SELECT format('ALTER ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE BYPASSRLS PASSWORD %L', :'bypass_role', :'bypass_pw') \gexec
SELECT format('ALTER ROLE emqx_auth WITH PASSWORD %L', :'emqx_pw') \gexec
SELECT format('ALTER ROLE parsense_exporter WITH PASSWORD %L', :'exp_pw') \gexec
SQL

echo "== 2. grants (tables were created by migrations, after initdb)"
$PSQL -c "GRANT USAGE ON SCHEMA public TO parsense_app, parsense_bypass, emqx_auth, parsense_exporter;"
$PSQL -c "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO parsense_app, parsense_bypass;"
$PSQL -c "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO parsense_app, parsense_bypass;"
# BUG-25: migrations have not run on a FRESH volume yet, so the mqtt tables do not exist and an unconditional
# grant killed the whole bootstrap (set -e). Guard each table grant with
# to_regclass and defer what is missing to the post-migrate pass; the script
# must exit 0 both passes.
$PSQL <<'SQL'
DO $$
BEGIN
  IF to_regclass('public.mqtt_device_credentials') IS NOT NULL THEN
    GRANT SELECT ON mqtt_device_credentials TO emqx_auth;
  ELSE
    RAISE NOTICE 'deferred: mqtt_device_credentials does not exist yet (pre-migrate pass)';
  END IF;
  IF to_regclass('public.mqtt_acl_rules') IS NOT NULL THEN
    GRANT SELECT ON mqtt_acl_rules TO emqx_auth;
  ELSE
    RAISE NOTICE 'deferred: mqtt_acl_rules does not exist yet (pre-migrate pass)';
  END IF;
  IF to_regclass('public.device_units') IS NOT NULL THEN
    GRANT SELECT ON device_units TO emqx_auth;
  ELSE
    RAISE NOTICE 'deferred: device_units does not exist yet (pre-migrate pass)';
  END IF;
  IF to_regclass('public.sensor_slots') IS NOT NULL THEN
    GRANT SELECT ON sensor_slots TO emqx_auth;
  ELSE
    RAISE NOTICE 'deferred: sensor_slots does not exist yet (pre-migrate pass)';
  END IF;
END
$$;
SQL

echo "== 3. subscriber & publisher tier credentials"
# Runs as parsense_admin: seeding PLATFORM infrastructure (org + slots)
# through FORCE-RLS as the app role is correctly fail-closed — the admin role
# (BYPASSRLS) is the sanctioned bootstrap path, same as migrate.
run_seed () {  # client-id username password
  $COMPOSE run --rm --no-deps \
    -e DATABASE_URL="postgres://$POSTGRES_ADMIN_USER:$POSTGRES_ADMIN_PASSWORD@postgres:5432/$DATABASE_NAME" \
    -e DATABASE_ADMIN_URL="" \
    daphne python manage.py \
    seed_subscriber_credentials --client-id "$1" --username "$2" --password "$3"
}
run_seed_pub () {  # client-id username password
  $COMPOSE run --rm --no-deps \
    -e DATABASE_URL="postgres://$POSTGRES_ADMIN_USER:$POSTGRES_ADMIN_PASSWORD@postgres:5432/$DATABASE_NAME" \
    -e DATABASE_ADMIN_URL="" \
    daphne python manage.py \
    seed_publisher_credentials --client-id "$1" --username "$2" --password "$3"
}
# BUG-25: the seeds need migrated tables (organizations, sensor_slots, ...).
# On a fresh pre-migrate volume they cannot run — defer them, exit 0.
SEEDS_READY=$($PSQL -tAc "SELECT to_regclass('public.sensor_slots') IS NOT NULL")
if [ "$SEEDS_READY" = "t" ]; then
  run_seed subscriber-01 "$SUBSCRIBER_USERNAME" "$SUBSCRIBER_PASSWORD"
  run_seed subscriber-02 "$SUBSCRIBER_USERNAME_2" "$SUBSCRIBER_PASSWORD_2"
  run_seed_pub parsense-backend "$PUBLISHER_USERNAME" "$PUBLISHER_PASSWORD"
else
  echo "deferred: mqtt seeds need migrated tables — re-run prod_bootstrap.sh AFTER manage.py migrate"
fi

echo "== bootstrap complete"
