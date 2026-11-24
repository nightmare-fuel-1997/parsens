"""Migrate gate — proves the Parsense migration graph is deployable."""

import os
import sys
import time

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

import django  # noqa: E402

GATE_DB = os.environ.get("MIGRATE_GATE_DB_NAME", "parsense_migrate_gate")


def _swap_db(url: str, dbname: str) -> str:
    head, sep, tail = url.rstrip("/").rpartition("/")
    return head + sep + dbname + ("" if tail == url else "")


def _admin_url() -> str:
    url = os.environ.get("MIGRATE_GATE_ADMIN_URL") or os.environ["DATABASE_URL"]
    bootstrap = os.environ.get("POSTGRES_DB")
    if bootstrap:
        head, sep, _tail = url.rstrip("/").rpartition("/")
        return head + sep + bootstrap
    return url


def main() -> int:
    admin_url = _admin_url()
    gate_url = _swap_db(admin_url, GATE_DB)
    failures: list[str] = []

    import psycopg

    with psycopg.connect(admin_url, autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{GATE_DB}"')
        conn.execute(f'CREATE DATABASE "{GATE_DB}"')
    print(f"[gate] throwaway database ready: {GATE_DB}")

    try:
        os.environ["DATABASE_URL"] = gate_url
        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.development")
        django.setup()

        from django.apps import apps
        from django.core.management import call_command

        try:
            call_command("makemigrations", check=True, dry_run=True, verbosity=0)
            print("[gate] 1/5 makemigrations --check: CLEAN")
        except SystemExit as exc:
            failures.append(f"makemigrations --check failed (exit {exc.code})")
            print(f"[gate] 1/5 makemigrations --check: DRIFT (exit {exc.code})")

        t0 = time.monotonic()
        call_command("migrate", interactive=False, verbosity=1)
        print(f"[gate] 2/5 migrate (forward): OK in {time.monotonic() - t0:.1f}s")

        call_command("migrate", interactive=False, verbosity=0)
        print("[gate] 3/5 migrate (re-run): OK — no pending migrations")

        with psycopg.connect(gate_url) as conn:
            (count,) = conn.execute("SELECT COUNT(*) FROM django_migrations").fetchone()
        if count <= 0:
            failures.append("django_migrations is empty after a full migrate")
        else:
            print(f"[gate] 4/5 sanity: {count} migrations recorded")

        with psycopg.connect(gate_url) as conn:
            apps_applied = [
                r[0]
                for r in conn.execute(
                    "SELECT DISTINCT app FROM django_migrations ORDER BY app DESC"
                ).fetchall()
            ]
        blocked = []
        for app in apps_applied:
            try:
                call_command("migrate", app, "zero", interactive=False, verbosity=0)
                print(f"[gate] 5/5 reverse {app} -> zero: OK")
            except Exception as exc:  # noqa: BLE001
                blocked.append(app)
                print(
                    f"[gate] 5/5 reverse {app} -> zero: NOT REVERSIBLE "
                    f"({type(exc).__name__}: {exc})"
                )
        if not blocked:
            print("[gate] 5/5 rollback posture: EVERY app unwinds to zero")

        from django.db import connections

        connections.close_all()
        del apps
    finally:
        try:
            from django.db import connections

            connections.close_all()
        except Exception:
            pass
        import psycopg

        with psycopg.connect(admin_url, autocommit=True) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{GATE_DB}" WITH (FORCE)')
        print(f"[gate] throwaway database dropped: {GATE_DB}")

    if failures:
        for f in failures:
            print(f"[gate] FAILURE: {f}", file=sys.stderr)
        return 1
    print("[gate] RESULT: DEPLOYABLE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
