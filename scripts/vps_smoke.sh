#!/usr/bin/env bash
# VPS smoke test — fail-loud API proof after bring-up.
# Usage (on the VPS, from the repo root):
#   bash scripts/vps_smoke.sh
# Optional authenticated leg:
#   SMOKE_USER=<user> SMOKE_PASSWORD=<pass> bash scripts/vps_smoke.sh
#
# Checks: containers up -> nginx -> API health -> postgres -> redis ->
# contract probes -> (optional) login. Exit 0 = all green.

set -euo pipefail
cd "$(dirname "$0")/.."
if [ -f .env ]; then
  set -a
  . ./.env
  set +a
fi

COMPOSE="docker compose -p parsense -f docker-compose.prod.yml -f docker-compose.vps.yml"
PASS=0
FAIL=0

check() { # name, command...
  local name="$1"; shift
  if "$@" >/dev/null 2>&1; then
    echo "PASS  $name"; PASS=$((PASS + 1))
  else
    echo "FAIL  $name"; FAIL=$((FAIL + 1))
  fi
}

echo "== 1. containers (all running)"
check "compose-ps" bash -c "states=\$($COMPOSE ps --format '{{.State}}'); [ -n \"\$states\" ] && ! printf '%s\n' \"\$states\" | grep -qv '^running$'"

echo "== 2. nginx on :80"
check "nginx-healthz" curl -fsS http://127.0.0.1:80/healthz

echo "== 3. API health through the stack (daphne exec probe)"
check "api-health" $COMPOSE exec -T daphne python -c \
  "import socket; s=socket.create_connection(('127.0.0.1',8000),4); s.sendall(b'GET /api/v1/health/ HTTP/1.0\r\nHost: localhost\r\n\r\n'); r=s.recv(64); assert r.startswith((b'HTTP/1.0 200', b'HTTP/1.1 200'))"

echo "== 4. postgres ready"
check "pg-isready" $COMPOSE exec -T postgres pg_isready

echo "== 5. redis answers"
check "redis-ping" $COMPOSE exec -T redis redis-cli -a "${REDIS_PASSWORD:?set REDIS_PASSWORD in .env}" ping

echo "== 6. RLS parity contract check"
PYTHON_BIN="$(command -v python3 || command -v python)"
check "rls-parity" "$PYTHON_BIN" scripts/check_rls_parity.py

if [ -n "${SMOKE_USER:-}" ] && [ -n "${SMOKE_PASSWORD:-}" ]; then
  echo "== 7. login (authenticated leg)"
  check "auth-login" curl -fsSk -X POST https://127.0.0.1/api/v1/auth/login/ \
    -H 'Content-Type: application/json' \
    -d "{\"identifier\":\"$SMOKE_USER\",\"password\":\"$SMOKE_PASSWORD\"}"
else
  echo "SKIP  auth-login (set SMOKE_USER + SMOKE_PASSWORD to enable)"
fi

echo "-------------------------------"
echo "smoke: $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
