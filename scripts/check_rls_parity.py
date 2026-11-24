#!/usr/bin/env python
"""Three-way RLS parity check across Parsense Django models, initdb/02_rls.sql, and migrations."""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

HYPERTABLES_RLS_IN_TELEMETRY = {"metric_hourly_aggregates"}
COMPRESSED_HYPERTABLES_EXEMPT_FROM_RLS = {"sensor_telemetry"}

KNOWN_GLOBAL_TABLES = {
    "accounts_user",
    "platform_staff_mfa",
    "user_sessions",
    "device_units",
    "sensor_metric_types",
    "system_configuration",
    "mqtt_device_credentials",
    "mqtt_acl_rules",
    "platform_audit_logs",
}


def _extract_class_db_table(cls: ast.ClassDef) -> str | None:
    for node in cls.body:
        if isinstance(node, ast.ClassDef) and node.name == "Meta":
            for stmt in node.body:
                if isinstance(stmt, ast.Assign):
                    for t in stmt.targets:
                        if isinstance(t, ast.Name) and t.id == "db_table":
                            if isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str):
                                return stmt.value.value
    return None


def _class_has_org_column(cls: ast.ClassDef) -> bool:
    for node in cls.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id in {"org", "org_id"}:
                    return True
    return False


def model_tenant_tables() -> tuple[set[str], set[str]]:
    """Return `(tenant_tables, global_tables)` parsed cleanly from `backend/apps/*/models.py`."""
    tenant_tables: set[str] = set()
    global_tables: set[str] = set()
    for path in sorted((REPO / "backend" / "apps").glob("*/models.py")):
        tree = ast.parse(path.read_text("utf-8"), filename=str(path))
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            db_table = _extract_class_db_table(node)
            if not db_table:
                continue
            if _class_has_org_column(node):
                tenant_tables.add(db_table)
            else:
                global_tables.add(db_table)
    return tenant_tables, global_tables


def initdb_rls_list() -> set[str]:
    text = (REPO / "initdb" / "02_rls.sql").read_text(encoding="utf-8")
    block = re.search(r"ARRAY\[(.*?)\];", text, re.S).group(1)
    return set(re.findall(r"'(\w+)'", block)) | HYPERTABLES_RLS_IN_TELEMETRY


def migration_rls_list() -> set[str]:
    path = REPO / "backend" / "apps" / "tenants" / "migrations" / "0002_rls_policies.py"
    text = path.read_text(encoding="utf-8")
    block = re.search(r"ARRAY\[(.*?)\];", text, re.S).group(1)
    return set(re.findall(r"'(\w+)'", block)) | HYPERTABLES_RLS_IN_TELEMETRY


def main() -> int:
    model_tenants, model_globals = model_tenant_tables()
    expected = model_tenants - COMPRESSED_HYPERTABLES_EXEMPT_FROM_RLS
    initdb_set = initdb_rls_list()
    mig_set = migration_rls_list()

    ok = True
    if not COMPRESSED_HYPERTABLES_EXEMPT_FROM_RLS.issubset(model_tenants):
        ok = False
        print(f"MISSING C-11 exempt tables from models: {sorted(COMPRESSED_HYPERTABLES_EXEMPT_FROM_RLS - model_tenants)}")

    if model_globals != KNOWN_GLOBAL_TABLES:
        ok = False
        print(
            f"DRIFT in global org-less tables:\n"
            f"  extra  : {sorted(model_globals - KNOWN_GLOBAL_TABLES)}\n"
            f"  missing: {sorted(KNOWN_GLOBAL_TABLES - model_globals)}"
        )

    for label, actual in (
        ("initdb/02_rls.sql", initdb_set),
        ("tenants/0002_rls_policies.py", mig_set),
    ):
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        if missing or extra:
            ok = False
            print(f"DRIFT in {label}:\n  missing: {missing}\n  extra  : {extra}")

    if ok:
        print(
            f"RLS PARITY OK: {len(expected)} enforced tenant tables, "
            f"{len(COMPRESSED_HYPERTABLES_EXEMPT_FROM_RLS)} C-11 exempt ({sorted(COMPRESSED_HYPERTABLES_EXEMPT_FROM_RLS)}), "
            f"{len(model_globals)} global org-less tables."
        )
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
