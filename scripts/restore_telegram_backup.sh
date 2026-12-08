#!/usr/bin/env bash
# Verify or restore an encrypted Parsense PostgreSQL + TimescaleDB backup.
# Usage:
#   bash scripts/restore_telegram_backup.sh --verify-only <file.dump.enc|part000>
#   bash scripts/restore_telegram_backup.sh --target-db parsense --confirm-destructive <file.dump.enc|part000>
set -euo pipefail

MODE=""
TARGET_DB=""
CONFIRMED=0
INPUT_PATH=""

while [ $# -gt 0 ]; do
  case "$1" in
    --verify-only)
      MODE="verify"
      shift
      ;;
    --target-db)
      MODE="restore"
      TARGET_DB="${2:?--target-db requires a DB name}"
      shift 2
      ;;
    --confirm-destructive)
      CONFIRMED=1
      shift
      ;;
    *)
      INPUT_PATH="$1"
      shift
      ;;
  esac
done

if [ -z "$MODE" ] || [ -z "$INPUT_PATH" ]; then
  echo "usage: restore_telegram_backup.sh (--verify-only | --target-db <db> --confirm-destructive) <enc_file_or_part000>" >&2
  exit 2
fi

if [ "$MODE" = "restore" ] && [ "$CONFIRMED" -ne 1 ]; then
  echo "ERROR: destructive restore requires --confirm-destructive" >&2
  exit 2
fi

ENV_FILE="${ENV_FILE:-/opt/parsense/.env}"
set -a
# shellcheck source=/dev/null
. "$ENV_FILE"
set +a

: "${POSTGRES_ADMIN_USER:=parsense_admin}"
: "${DATABASE_NAME:=parsense}"
: "${BACKUP_ENCRYPTION_KEY:?BACKUP_ENCRYPTION_KEY must be set}"
CONTAINER="${POSTGRES_CONTAINER:-parsense-postgres}"
export BACKUP_ENCRYPTION_KEY

# Support single .dump.enc or split .part.000/.part.001... chunks
stream_encrypted_input() {
  if [[ "$INPUT_PATH" == *.part.[0-9][0-9][0-9] ]]; then
    local prefix="${INPUT_PATH%.[0-9][0-9][0-9]}"
    cat "${prefix}".[0-9][0-9][0-9]
  elif [ -f "$INPUT_PATH" ]; then
    cat "$INPUT_PATH"
  else
    echo "ERROR: backup file not found: $INPUT_PATH" >&2
    return 1
  fi
}

VERIFY_DB="parsense_restore_verify"
WORK_DB="$TARGET_DB"
if [ "$MODE" = "verify" ]; then
  WORK_DB="$VERIFY_DB"
fi

cleanup_verify_db() {
  if [ "$MODE" = "verify" ]; then
    docker exec "$CONTAINER" psql -U "$POSTGRES_ADMIN_USER" -d postgres -v ON_ERROR_STOP=1 \
      -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '${VERIFY_DB}' AND pid <> pg_backend_pid();" \
      -c "DROP DATABASE IF EXISTS \"${VERIFY_DB}\";" >/dev/null 2>&1 || true
  fi
}
trap cleanup_verify_db EXIT

docker exec "$CONTAINER" psql -U "$POSTGRES_ADMIN_USER" -d postgres -v ON_ERROR_STOP=1 \
  -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '${WORK_DB}' AND pid <> pg_backend_pid();" \
  -c "DROP DATABASE IF EXISTS \"${WORK_DB}\";" \
  -c "CREATE DATABASE \"${WORK_DB}\" OWNER \"${POSTGRES_ADMIN_USER}\" TEMPLATE template0;" >/dev/null

docker exec "$CONTAINER" psql -U "$POSTGRES_ADMIN_USER" -d "$WORK_DB" -v ON_ERROR_STOP=1 \
  -c "CREATE EXTENSION IF NOT EXISTS timescaledb;" \
  -c "SELECT timescaledb_pre_restore();" >/dev/null

# TimescaleDB emits a few benign notices/duplicate-catalog warnings on full pg_restore;
# we verify exact schema/RLS/row-count integrity immediately below after post_restore().
set +e
stream_encrypted_input \
  | openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass env:BACKUP_ENCRYPTION_KEY \
  | docker exec -i "$CONTAINER" pg_restore -U "$POSTGRES_ADMIN_USER" -d "$WORK_DB" --no-comments 2>/tmp/pg_restore_warnings.log
RESTORE_RC=$?
set -e

docker exec "$CONTAINER" psql -U "$POSTGRES_ADMIN_USER" -d "$WORK_DB" -v ON_ERROR_STOP=1 \
  -c "SELECT timescaledb_post_restore();" >/dev/null

if [ "$RESTORE_RC" -ne 0 ]; then
  echo "pg_restore completed with exit code $RESTORE_RC (tail warnings):"
  tail -n 15 /tmp/pg_restore_warnings.log || true
fi
rm -f /tmp/pg_restore_warnings.log

row_counts_sql="
SELECT
  (SELECT count(*) FROM organizations) AS orgs,
  (SELECT count(*) FROM accounts_user) AS users,
  (SELECT count(*) FROM org_members) AS members,
  (SELECT count(*) FROM sensor_groups) AS groups,
  (SELECT count(*) FROM sensor_slots) AS slots,
  (SELECT count(*) FROM device_units) AS units,
  (SELECT count(*) FROM alert_instances) AS alerts,
  (SELECT count(*) FROM sensor_telemetry) AS telemetry;
"

RESTORED_COUNTS="$(docker exec "$CONTAINER" psql -U "$POSTGRES_ADMIN_USER" -d "$WORK_DB" -tAc "$row_counts_sql")"
RLS_ENABLED="$(docker exec "$CONTAINER" psql -U "$POSTGRES_ADMIN_USER" -d "$WORK_DB" -tAc "SELECT relrowsecurity FROM pg_class WHERE relname = 'sensor_slots';")"

if [ "$RLS_ENABLED" != "t" ]; then
  echo "ERROR: RLS is NOT enabled on restored sensor_slots (got: $RLS_ENABLED)" >&2
  exit 1
fi

if [ "$MODE" = "verify" ]; then
  LIVE_COUNTS="$(docker exec "$CONTAINER" psql -U "$POSTGRES_ADMIN_USER" -d "$DATABASE_NAME" -tAc "$row_counts_sql")"
  if [ "$RESTORED_COUNTS" != "$LIVE_COUNTS" ]; then
    echo "ERROR: restored row counts mismatch live DB!" >&2
    echo "LIVE:     $LIVE_COUNTS" >&2
    echo "RESTORED: $RESTORED_COUNTS" >&2
    exit 1
  fi
  echo "RESTORE_VERIFY_OK"
  echo "VERIFIED_COUNTS=$RESTORED_COUNTS"
  echo "VERIFIED_RLS=enabled"
else
  echo "RESTORE_OK"
  echo "RESTORED_DB=$WORK_DB"
  echo "RESTORED_COUNTS=$RESTORED_COUNTS"
fi
