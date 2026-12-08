#!/usr/bin/env bash
# Encrypted PostgreSQL + TimescaleDB backup to local rotation & Telegram Bot API.
set -euo pipefail

ENV_FILE="${ENV_FILE:-/opt/parsense/.env}"
if [ ! -f "$ENV_FILE" ]; then
  echo "ERROR: env file not found: $ENV_FILE" >&2
  exit 1
fi

set -a
# shellcheck source=/dev/null
. "$ENV_FILE"
set +a

: "${POSTGRES_ADMIN_USER:=parsense_admin}"
: "${DATABASE_NAME:=parsense}"
: "${TELEGRAM_ERROR_BOT_TOKEN:?TELEGRAM_ERROR_BOT_TOKEN must be set}"
: "${BACKUP_ENCRYPTION_KEY:?BACKUP_ENCRYPTION_KEY must be set}"

CHAT_ID="${TELEGRAM_BACKUP_CHAT_ID:-${TELEGRAM_ERROR_CHAT_ID:-}}"
THREAD_ID="${TELEGRAM_BACKUP_THREAD_ID:-${TELEGRAM_ERROR_THREAD_ID:-}}"
if [ -z "$CHAT_ID" ]; then
  echo "ERROR: TELEGRAM_BACKUP_CHAT_ID or TELEGRAM_ERROR_CHAT_ID must be set" >&2
  exit 1
fi

API_BASE="${TELEGRAM_API_BASE_URL:-https://api.telegram.org}"
API_BASE="${API_BASE%/}"
PROXY_URL="${TELEGRAM_PROXY_URL:-}"
BACKUP_DIR="${BACKUP_DIR:-/backups/parsense}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-7}"
CONTAINER="${POSTGRES_CONTAINER:-parsense-postgres}"
CHUNK_LIMIT_BYTES=$((45 * 1024 * 1024))

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

STAMP="$(date -u +%Y%m%d_%H%M%SZ)"
BASE_NAME="parsense_${DATABASE_NAME}_${STAMP}.dump"
RAW_DUMP="$BACKUP_DIR/${BASE_NAME}.tmp"
ENC_FILE="$BACKUP_DIR/${BASE_NAME}.enc"
PART_PREFIX="${ENC_FILE}.part."

tg_curl() {
  if [ -n "$PROXY_URL" ]; then
    curl -fsS --max-time 60 -x "$PROXY_URL" "$@"
  else
    curl -fsS --max-time 60 "$@"
  fi
}

send_tg_text() {
  local msg="$1"
  local args=(
    -X POST "${API_BASE}/bot${TELEGRAM_ERROR_BOT_TOKEN}/sendMessage"
    --data-urlencode "chat_id=${CHAT_ID}"
    --data-urlencode "text=${msg}"
  )
  if [ -n "$THREAD_ID" ]; then
    args+=(--data-urlencode "message_thread_id=${THREAD_ID}")
  fi
  tg_curl "${args[@]}" >/dev/null || true
}

cleanup() {
  rm -f "$RAW_DUMP" "${PART_PREFIX}"* 2>/dev/null || true
}
trap cleanup EXIT

on_error() {
  local line="$1"
  send_tg_text "Parsense backup FAILED on line ${line} (${STAMP}, host=$(hostname))"
}
trap 'on_error $LINENO' ERR

export BACKUP_ENCRYPTION_KEY

# 1. Dump PostgreSQL + TimescaleDB custom compressed format
docker exec "$CONTAINER" pg_dump -U "$POSTGRES_ADMIN_USER" -d "$DATABASE_NAME" -Fc -Z 9 > "$RAW_DUMP"

# 2. Encrypt with AES-256-CBC + PBKDF2 and discard plaintext dump immediately
openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt \
  -in "$RAW_DUMP" -out "$ENC_FILE" -pass env:BACKUP_ENCRYPTION_KEY
rm -f "$RAW_DUMP"
chmod 600 "$ENC_FILE"

# 3. Verify encrypted archive can be decrypted and parsed by pg_restore before uploading
openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 \
  -in "$ENC_FILE" -pass env:BACKUP_ENCRYPTION_KEY \
  | docker exec -i "$CONTAINER" pg_restore --list >/dev/null

SHA256="$(sha256sum "$ENC_FILE" | awk '{print $1}')"
SIZE_BYTES="$(stat -c %s "$ENC_FILE")"
SIZE_HUMAN="$(du -h "$ENC_FILE" | awk '{print $1}')"

ROW_SUMMARY="$(docker exec "$CONTAINER" psql -U "$POSTGRES_ADMIN_USER" -d "$DATABASE_NAME" -tAc "
SELECT format(
  'orgs=%s users=%s slots=%s units=%s alerts=%s tel=%s',
  (SELECT count(*) FROM organizations),
  (SELECT count(*) FROM accounts_user),
  (SELECT count(*) FROM sensor_slots),
  (SELECT count(*) FROM device_units),
  (SELECT count(*) FROM alert_instances),
  (SELECT count(*) FROM sensor_telemetry)
);
")"

upload_doc() {
  local doc_path="$1"
  local caption="$2"
  local args=(
    -F "chat_id=${CHAT_ID}"
    -F "document=@${doc_path}"
    -F "caption=${caption}"
  )
  if [ -n "$THREAD_ID" ]; then
    args+=(-F "message_thread_id=${THREAD_ID}")
  fi
  local resp
  resp="$(tg_curl -X POST "${API_BASE}/bot${TELEGRAM_ERROR_BOT_TOKEN}/sendDocument" "${args[@]}")"
  python3 - "$resp" <<'PY'
import json, sys
data = json.loads(sys.argv[1])
if not data.get("ok"):
    raise SystemExit(f"Telegram upload error: {data}")
doc = (data.get("result") or {}).get("document") or {}
print(doc.get("file_id", ""))
PY
}

FILE_IDS=()
if [ "$SIZE_BYTES" -le "$CHUNK_LIMIT_BYTES" ]; then
  CAPTION="Parsense DB Backup (${STAMP})
DB: ${DATABASE_NAME} | Size: ${SIZE_HUMAN} (${SIZE_BYTES} B)
Rows: ${ROW_SUMMARY}
SHA256: ${SHA256}
Decrypt: openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -in <file>.enc -out restore.dump"
  FID="$(upload_doc "$ENC_FILE" "$CAPTION")"
  FILE_IDS+=("$FID")
else
  split -b "$CHUNK_LIMIT_BYTES" -d -a 3 "$ENC_FILE" "$PART_PREFIX"
  PARTS=("${PART_PREFIX}"*)
  TOTAL="${#PARTS[@]}"
  IDX=1
  for part in "${PARTS[@]}"; do
    PART_SHA="$(sha256sum "$part" | awk '{print $1}')"
    CAPTION="Parsense DB Backup (${STAMP}) [part ${IDX}/${TOTAL}]
Full SHA256: ${SHA256}
Part SHA256: ${PART_SHA}
Rows: ${ROW_SUMMARY}"
    FID="$(upload_doc "$part" "$CAPTION")"
    FILE_IDS+=("$FID")
    IDX=$((IDX + 1))
  done
  rm -f "${PART_PREFIX}"*
fi

# 4. Rotate old local encrypted backups beyond retention window
find "$BACKUP_DIR" -maxdepth 1 -type f -name "parsense_${DATABASE_NAME}_*.dump.enc" -mtime +"$RETENTION_DAYS" -delete

echo "BACKUP_OK"
echo "BACKUP_FILE=$ENC_FILE"
echo "BACKUP_SIZE_BYTES=$SIZE_BYTES"
echo "BACKUP_SHA256=$SHA256"
echo "BACKUP_ROWS=$ROW_SUMMARY"
echo "TELEGRAM_FILE_ID=${FILE_IDS[*]}"
