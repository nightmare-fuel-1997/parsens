#!/usr/bin/env bash
# Lightweight 5-minute watchdog for disk space and Parsense Docker container health.
set -euo pipefail

ENV_FILE="${ENV_FILE:-/opt/parsense/.env}"
if [ ! -f "$ENV_FILE" ]; then
  exit 0
fi

set -a
# shellcheck source=/dev/null
. "$ENV_FILE"
set +a

BOT_TOKEN="${TELEGRAM_ERROR_BOT_TOKEN:-}"
CHAT_ID="${TELEGRAM_BACKUP_CHAT_ID:-${TELEGRAM_ERROR_CHAT_ID:-}}"
THREAD_ID="${TELEGRAM_BACKUP_THREAD_ID:-${TELEGRAM_ERROR_THREAD_ID:-}}"
API_BASE="${TELEGRAM_API_BASE_URL:-https://api.telegram.org}"
API_BASE="${API_BASE%/}"
PROXY_URL="${TELEGRAM_PROXY_URL:-}"
DISK_THRESHOLD="${WATCHDOG_DISK_PCT:-80}"
STATE_FILE="/tmp/parsense_watchdog_state"
REPEAT_SEC=3600

send_tg() {
  local msg="$1"
  [ -n "$BOT_TOKEN" ] && [ -n "$CHAT_ID" ] || return 0
  local args=(
    -fsS --max-time 20 -X POST "${API_BASE}/bot${BOT_TOKEN}/sendMessage"
    --data-urlencode "chat_id=${CHAT_ID}"
    --data-urlencode "text=${msg}"
  )
  if [ -n "$PROXY_URL" ]; then
    args=(-x "$PROXY_URL" "${args[@]}")
  fi
  if [ -n "$THREAD_ID" ]; then
    args+=(--data-urlencode "message_thread_id=${THREAD_ID}")
  fi
  curl "${args[@]}" >/dev/null || true
}

ISSUES=()

DISK_PCT="$(df -P / | awk 'NR==2 {gsub("%","",$5); print $5}')"
if [ "${DISK_PCT:-0}" -ge "$DISK_THRESHOLD" ]; then
  DISK_FREE="$(df -h / | awk 'NR==2 {print $4}')"
  ISSUES+=("Disk usage at ${DISK_PCT}% (free ${DISK_FREE}, threshold ${DISK_THRESHOLD}%)")
fi

while IFS='|' read -r cname cstate cstatus; do
  [ -n "$cname" ] || continue
  if [ "$cstate" != "running" ] || [[ "$cstatus" == *"unhealthy"* ]]; then
    ISSUES+=("Container ${cname}: state=${cstate}, status=${cstatus}")
  fi
done < <(docker ps -a --filter 'name=^parsense-' --format '{{.Names}}|{{.State}}|{{.Status}}' | grep -v 'parsense_ci' || true)

NOW_TS="$(date +%s)"
PREV_LINE=""
[ -f "$STATE_FILE" ] && PREV_LINE="$(cat "$STATE_FILE" 2>/dev/null || true)"

if [ "${#ISSUES[@]}" -eq 0 ]; then
  if [[ "$PREV_LINE" == ALERT:* ]]; then
    send_tg "Parsense RECOVERED ($(hostname)): disk=${DISK_PCT}% and all parsense-* containers healthy."
  fi
  echo "OK:${NOW_TS}" > "$STATE_FILE"
  exit 0
fi

MSG_BODY="$(printf '%s\n' "${ISSUES[@]}")"
HASH="$(printf '%s' "$MSG_BODY" | sha256sum | awk '{print $1}')"

SHOULD_SEND=0
if [[ "$PREV_LINE" != ALERT:* ]]; then
  SHOULD_SEND=1
else
  PREV_TS="$(echo "$PREV_LINE" | cut -d: -f2)"
  PREV_HASH="$(echo "$PREV_LINE" | cut -d: -f3)"
  if [ "$HASH" != "$PREV_HASH" ] || [ $((NOW_TS - ${PREV_TS:-0})) -ge "$REPEAT_SEC" ]; then
    SHOULD_SEND=1
  fi
fi

if [ "$SHOULD_SEND" -eq 1 ]; then
  send_tg "Parsense ALERT ($(hostname)):
${MSG_BODY}"
  echo "ALERT:${NOW_TS}:${HASH}" > "$STATE_FILE"
fi
