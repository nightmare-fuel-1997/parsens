# Parsense (`parsense`) On-Call Runbook

All deployment and troubleshooting commands run strictly inside `/opt/parsense` with Compose project name `parsense` (never interfere with other projects on shared hosts).

## Quick Health Triage
```bash
cd /opt/parsense
docker compose -p parsense ps
docker logs --tail 80 parsense-daphne
docker logs --tail 80 parsense-celery-worker
docker logs --tail 80 parsense-subscriber-01
PARSENSE_BASE_URL=http://127.0.0.1:8000 python ops/health-check.py
```

## Dead-Letter Queue Inspection
```bash
docker exec parsense-redis redis-cli -a "$REDIS_PASSWORD" XLEN telemetry:dead_letter
docker exec parsense-redis redis-cli -a "$REDIS_PASSWORD" XRANGE telemetry:dead_letter - + COUNT 5
```

## RLS Parity Verification
```bash
python scripts/check_rls_parity.py
```
