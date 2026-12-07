"""Shared Parsense pytest fixtures for SQLite fast runs & PostgreSQL FORCE-RLS CI."""

from __future__ import annotations

import fnmatch
import importlib.util
import os
import re
import time
from pathlib import Path

import pytest
from django.core.cache import cache
from django.db import connection

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
INITDB_DIR = Path(os.environ.get("PARSENSE_INITDB_DIR", str(REPO_ROOT / "initdb")))

_UNMANAGED_TABLES = ("sensor_telemetry", "metric_hourly_aggregates")
_REFERENCE_TABLES = ("system_configuration", "sensor_metric_types")

SQLITE_UNMANAGED_DDL = [
    """
    CREATE TABLE IF NOT EXISTS sensor_telemetry (
        server_received_ts DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        device_ts DATETIME NOT NULL,
        org_id TEXT NOT NULL,
        slot_id INTEGER NOT NULL,
        unit_id TEXT,
        metrics TEXT NOT NULL DEFAULT '{}',
        sensor_errors TEXT DEFAULT '[]',
        clock_drift INTEGER DEFAULT 0
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS metric_hourly_aggregates (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        bucket_hr DATETIME NOT NULL,
        org_id TEXT NOT NULL,
        slot_id INTEGER NOT NULL,
        metric_key TEXT NOT NULL,
        avg_val REAL,
        min_val REAL,
        max_val REAL,
        stddev_val REAL,
        sample_count INTEGER NOT NULL DEFAULT 0,
        high_variance INTEGER DEFAULT 0
    );
    """,
]


class InMemoryRedis:
    """Thread-safe deterministic Redis test double supporting Strings, Hashes, Lists & Streams."""

    def __init__(self):
        self.kv: dict[str, str] = {}
        self.exp: dict[str, float] = {}
        self.hashes: dict[str, dict[str, str]] = {}
        self.lists: dict[str, list[str]] = {}
        self.streams: dict[str, list[tuple[str, dict[str, str]]]] = {}
        self.groups: dict[tuple[str, str], dict] = {}
        self._seq = 0

    def _prune(self, key: str) -> None:
        exp_at = self.exp.get(key)
        if exp_at is not None and time.time() >= exp_at:
            self.kv.pop(key, None)
            self.exp.pop(key, None)
            self.hashes.pop(key, None)

    def ping(self):
        return True

    def get(self, key: str):
        self._prune(key)
        return self.kv.get(key)

    def set(self, key: str, value, ex=None, nx=False):
        self._prune(key)
        if nx and key in self.kv:
            return False
        self.kv[key] = str(value)
        if ex is not None:
            self.exp[key] = time.time() + int(ex)
        return True

    def expire(self, key: str, seconds: int):
        self.exp[key] = time.time() + int(seconds)
        return True

    def ttl(self, key: str) -> int:
        self._prune(key)
        if key not in self.kv:
            return -2
        exp_at = self.exp.get(key)
        if exp_at is None:
            return -1
        return max(0, int(exp_at - time.time()))

    def delete(self, *keys: str) -> int:
        cnt = 0
        for k in keys:
            if k in self.kv or k in self.hashes or k in self.lists:
                cnt += 1
            self.kv.pop(k, None)
            self.exp.pop(k, None)
            self.hashes.pop(k, None)
            self.lists.pop(k, None)
        return cnt

    def incr(self, key: str, amount: int = 1) -> int:
        self._prune(key)
        cur = int(self.kv.get(key, "0")) + int(amount)
        self.kv[key] = str(cur)
        return cur

    def incrby(self, key: str, amount: int = 1) -> int:
        return self.incr(key, amount)

    def decr(self, key: str, amount: int = 1) -> int:
        return self.incr(key, -int(amount))

    def hset(self, key: str, mapping: dict | None = None, **kwargs):
        data = dict(mapping or {})
        data.update(kwargs)
        bucket = self.hashes.setdefault(key, {})
        for k, v in data.items():
            bucket[str(k)] = str(v)
        return len(data)

    def hget(self, key: str, field: str):
        return self.hashes.get(key, {}).get(field)

    def hgetall(self, key: str) -> dict[str, str]:
        return dict(self.hashes.get(key, {}))

    def rpush(self, key: str, *values):
        lst = self.lists.setdefault(key, [])
        lst.extend(str(v) for v in values)
        return len(lst)

    def lpop(self, key: str):
        lst = self.lists.get(key)
        if not lst:
            return None
        return lst.pop(0)

    def ltrim(self, key: str, start: int, end: int):
        lst = self.lists.get(key, [])
        if start < 0:
            start = max(0, len(lst) + start)
        if end == -1:
            self.lists[key] = lst[start:]
        else:
            self.lists[key] = lst[start : end + 1]
        return True

    def llen(self, key: str) -> int:
        return len(self.lists.get(key, []))

    def xadd(self, stream: str, fields: dict, maxlen=None, approximate=False) -> str:
        self._seq += 1
        entry_id = f"{int(time.time() * 1000)}-{self._seq}"
        lst = self.streams.setdefault(stream, [])
        lst.append((entry_id, {str(k): str(v) for k, v in fields.items()}))
        if maxlen is not None and len(lst) > int(maxlen):
            self.streams[stream] = lst[-int(maxlen) :]
        return entry_id

    def xlen(self, stream: str) -> int:
        return len(self.streams.get(stream, []))

    def xrange(self, stream: str, min: str = "-", max: str = "+", count: int | None = None):
        items = self.streams.get(stream, [])
        out = []
        for eid, f in items:
            if (min == "-" or eid >= min) and (max == "+" or eid <= max):
                out.append((eid, f))
                if count and len(out) >= count:
                    break
        return out

    def xdel(self, stream: str, *ids: str) -> int:
        lst = self.streams.get(stream, [])
        before = len(lst)
        id_set = set(ids)
        deleted_indices = [idx for idx, item in enumerate(lst) if item[0] in id_set]
        if deleted_indices:
            for (s_name, _grp), g in self.groups.items():
                if s_name == stream:
                    dec = sum(1 for idx in deleted_indices if idx < g["cursor"])
                    g["cursor"] = max(0, g["cursor"] - dec)
        self.streams[stream] = [item for item in lst if item[0] not in id_set]
        return before - len(self.streams[stream])

    def xgroup_create(self, stream: str, group: str, id: str = "0", mkstream: bool = False):
        if mkstream and stream not in self.streams:
            self.streams[stream] = []
        if (stream, group) in self.groups:
            raise RuntimeError("BUSYGROUP Consumer Group name already exists")
        self.groups[(stream, group)] = {"cursor": 0, "pending": set(), "acked": set()}

    def xreadgroup(self, group: str, consumer: str, streams: dict, count: int = 100, block: int = 0):
        results = []
        for stream_name, _ in streams.items():
            g = self.groups.setdefault((stream_name, group), {"cursor": 0, "pending": set(), "acked": set()})
            all_items = self.streams.get(stream_name, [])
            slice_items = all_items[g["cursor"] : g["cursor"] + count]
            if slice_items:
                g["cursor"] += len(slice_items)
                for eid, _ in slice_items:
                    g["pending"].add(eid)
                results.append((stream_name, slice_items))
        return results

    def xack(self, stream: str, group: str, *ids: str) -> int:
        g = self.groups.get((stream, group))
        if not g:
            return 0
        cnt = 0
        for eid in ids:
            if eid in g["pending"]:
                g["pending"].remove(eid)
                g["acked"].add(eid)
                cnt += 1
        return cnt

    def xpending_range(self, stream: str, group: str, min: str = "-", max: str = "+", count: int = 100):
        return []

    def scan_iter(self, pattern: str = "*"):
        all_keys = set(self.kv.keys()) | set(self.hashes.keys())
        for k in sorted(all_keys):
            if fnmatch.fnmatch(k, pattern):
                yield k

    def eval(self, *_args, **_kwargs):
        raise NotImplementedError("InMemoryRedis uses Python fallback path")


class FakeMqttPublishInfo:
    rc = 0

    def wait_for_publish(self, timeout=None):
        return None

    def is_published(self):
        return True


class FakeMqttClient:
    """Records all outbound broker publishes for protocol & wire-budget assertions."""

    def __init__(self):
        self.published: list[dict] = []

    def is_connected(self):
        return True

    def publish(self, topic, payload, qos=1, retain=False):
        self.published.append(
            {
                "topic": topic,
                "payload": payload,
                "qos": qos,
                "retain": retain,
            }
        )
        return FakeMqttPublishInfo()


def _seed_reference_data():
    from apps.accounts.system import get_system_user
    from apps.system_config.migrations import __file__ as _sc_pkg
    from apps.system_config.models import SystemConfiguration
    from apps.telemetry.models import SensorMetricType

    seed_cfg_path = Path(_sc_pkg).parent / "0002_seed_configuration.py"
    spec = importlib.util.spec_from_file_location("seed_cfg", seed_cfg_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for k, v, d in mod.SEED_ROWS:
        SystemConfiguration.objects.get_or_create(key=k, defaults={"value": v, "description": d})

    seed_met_path = BACKEND_DIR / "apps" / "telemetry" / "migrations" / "0003_seed_metric_types.py"
    spec2 = importlib.util.spec_from_file_location("seed_met", seed_met_path)
    mod2 = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(mod2)
    for key, display_name, unit, vtype, tier1, icon in mod2.METRIC_ROWS:
        SensorMetricType.objects.get_or_create(
            metric_key=key,
            defaults={
                "display_name": display_name,
                "unit": unit,
                "value_type": vtype,
                "is_tier1": tier1,
                "icon_name": icon,
            },
        )
    get_system_user()


def _install_cascade_flush(db_conn) -> None:
    ops_cls = type(db_conn.ops)
    if getattr(ops_cls, "_parsense_cascade_flush_installed", False):
        return
    orig_sql_flush = ops_cls.sql_flush

    def _wrapped_sql_flush(self, style, tables, reset_sequences=False, allow_cascade=False):
        filtered = [t for t in tables if t not in _REFERENCE_TABLES]
        with self.connection.cursor() as cursor:
            existing = set(self.connection.introspection.table_names(cursor))
        for extra in _UNMANAGED_TABLES:
            if extra in existing and extra not in filtered:
                filtered.append(extra)
        return orig_sql_flush(
            self,
            style,
            filtered,
            reset_sequences=reset_sequences,
            allow_cascade=True,
        )

    ops_cls.sql_flush = _wrapped_sql_flush
    ops_cls._parsense_cascade_flush_installed = True


def _materialize_unmanaged_tables():
    _install_cascade_flush(connection)
    if connection.vendor == "sqlite":
        with connection.cursor() as cursor:
            for ddl in SQLITE_UNMANAGED_DDL:
                cursor.execute(ddl)
    elif connection.vendor == "postgresql":
        spec = importlib.util.spec_from_file_location(
            "ts_mig",
            BACKEND_DIR / "apps" / "telemetry" / "migrations" / "0002_timescale_hypertables.py",
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with connection.cursor() as cursor:
            if not cursor.execute("SELECT to_regclass('public.sensor_telemetry') IS NOT NULL").fetchone()[0]:
                cursor.execute(mod.PG_FORWARD_SQL)


@pytest.fixture(scope="session")
def django_db_setup(
    request,
    django_test_environment,
    django_db_blocker,
    django_db_use_migrations,
    django_db_keepdb,
    django_db_createdb,
    django_db_modify_db_settings,
):
    from django.test.utils import setup_databases, teardown_databases
    from pytest_django.fixtures import _disable_migrations, _get_databases_for_setup

    setup_databases_args = {}
    if not django_db_use_migrations:
        _disable_migrations()
    if django_db_keepdb and not django_db_createdb:
        setup_databases_args["keepdb"] = True
    aliases, serialized_aliases = _get_databases_for_setup(request.session.items)

    with django_db_blocker.unblock():
        db_cfg = setup_databases(
            verbosity=request.config.option.verbose,
            interactive=False,
            aliases=aliases,
            serialized_aliases=serialized_aliases,
            **setup_databases_args,
        )
        _materialize_unmanaged_tables()
        _seed_reference_data()
        if connection.vendor == "postgresql" and not django_db_use_migrations:
            with connection.cursor() as cursor:
                cursor.execute((INITDB_DIR / "01_roles.sql").read_text(encoding="utf-8"))
                cursor.execute((INITDB_DIR / "02_rls.sql").read_text(encoding="utf-8"))

    yield

    if not django_db_keepdb:
        with django_db_blocker.unblock():
            teardown_databases(db_cfg, verbosity=request.config.option.verbose)


@pytest.fixture(autouse=True)
def _parsense_isolation_defaults(settings):
    """Install in-memory Channel layer, fake Redis, and fake MQTT publisher per test."""
    from apps.accounts import otp
    from apps.alerts.services import notifications, redis_keys
    from apps.devices import cache as dev_cache
    from apps.mqtt_auth import publisher
    from apps.telemetry import consumers

    settings.CHANNEL_LAYERS = {
        "default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}
    }
    try:
        cache.clear()
    except Exception:
        pass

    r = InMemoryRedis()
    fake_mqtt = FakeMqttClient()

    otp.set_redis_client(r)
    otp.set_otp_dispatcher(None)
    dev_cache.set_redis_client(r)
    redis_keys.set_redis_client(r)
    consumers.set_redis_client(r)
    publisher.set_client(fake_mqtt)
    notifications.clear_adapters()

    yield {"redis": r, "mqtt": fake_mqtt}

    otp.set_otp_dispatcher(None)
    publisher.reset()
    notifications.clear_adapters()


@pytest.fixture
def redis_mock(_parsense_isolation_defaults) -> InMemoryRedis:
    return _parsense_isolation_defaults["redis"]


@pytest.fixture
def fake_mqtt(_parsense_isolation_defaults) -> FakeMqttClient:
    return _parsense_isolation_defaults["mqtt"]


@pytest.fixture
def org_factory(db):
    from apps.tenants.context import tenant_context
    from apps.tenants.models import Organization

    _seed_reference_data()
    _materialize_unmanaged_tables()

    def _make(name: str = "Parsense Test Org"):
        import uuid

        oid = uuid.uuid4()
        with tenant_context(oid):
            return Organization.objects.create(org_id=oid, name=name)

    return _make


@pytest.fixture
def user_factory(db):
    from apps.accounts.models import OrgMember, User
    from apps.tenants.context import tenant_context

    counter = {"n": 0}

    def _make(
        *,
        org=None,
        role: str = "owner",
        username: str | None = None,
        email: str | None = None,
        phone_number: str | None = None,
        password: str = "Str0ngPass!23",
        is_platform_staff: bool = False,
        staff_role: str | None = None,
        is_superuser: bool = False,
    ):
        counter["n"] += 1
        idx = counter["n"]
        uname = username or f"user_{idx}"
        user = User.objects.create_user(
            username=uname,
            email=email,
            phone_number=phone_number,
            password=password,
            is_platform_staff=is_platform_staff,
            staff_role=staff_role,
            is_superuser=is_superuser,
            is_staff=is_superuser,
        )
        if org is not None:
            with tenant_context(org.org_id):
                OrgMember.objects.create(org=org, user=user, role=role, is_active=True)
        return user

    return _make


@pytest.fixture
def api_client():
    from rest_framework.test import APIClient

    return APIClient()


def auth_headers_for(user, *, org=None, roles=None, extra_claims=None) -> dict[str, str]:
    from apps.accounts.serializers import build_token_pair_for_user, resolve_active_membership

    if org is not None:
        class _M:
            org_id = org.org_id

        refresh = build_token_pair_for_user(user, _M(), roles or ["owner"])
        access = refresh.access_token
    else:
        member, mem_roles = resolve_active_membership(user)
        refresh = build_token_pair_for_user(user, member, mem_roles)
        access = refresh.access_token

    if extra_claims:
        for k, v in extra_claims.items():
            access[k] = v
    return {"HTTP_AUTHORIZATION": f"Bearer {str(access)}"}
