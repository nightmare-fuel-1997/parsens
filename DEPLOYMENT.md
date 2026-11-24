# Deployment Runbook — Parsense Backend (`parsense`)

All deployment, CI rehearsal, and backup/restore operations MUST run inside an isolated directory (such as `/opt/parsense`) with Compose project name `parsense` or `parsense_ci` (never interfere with unrelated projects on shared servers).

## Quick Isolated CI Verification
```bash
cd /opt/parsense
docker compose -f docker-compose.ci.yml -p parsense_ci run --rm --build migrate-gate
docker compose -f docker-compose.ci.yml -p parsense_ci run --rm --build test
docker compose -f docker-compose.ci.yml -p parsense_ci run --rm --build e2e-bootstrap
```

## Production Stack Bring-Up
```bash
cd /opt/parsense
docker compose -p parsense --env-file .env -f docker-compose.prod.yml up -d --build
```

## Notes on TimescaleDB Backups & Restores
- Both `sensor_telemetry` and `metric_hourly_aggregates` are TimescaleDB hypertables; run restores through `scripts/restore.sh` (runs `timescaledb_pre_restore()` / `timescaledb_post_restore()`).
- Run `pg_dump` / backups under `parsense_admin` (`POSTGRES_ADMIN_USER`), not `parsense_app`, because tenant tables enforce `FORCE ROW LEVEL SECURITY`.
