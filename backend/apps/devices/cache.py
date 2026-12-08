"""Authoritative Redis and Django cache invalidation for Parsense SensorSlot & DeviceUnit."""

from __future__ import annotations

import logging
import os

import redis

logger = logging.getLogger(__name__)

_redis_client = None


def get_redis_client():
    global _redis_client
    if _redis_client is None:
        redis_url = os.environ.get("REDIS_URL", "redis://:dev_redis_password@localhost:6379")
        _redis_client = redis.Redis.from_url(redis_url, decode_responses=True)
    return _redis_client


def set_redis_client(client) -> None:
    """Inject a mock/fake Redis client for tests."""
    global _redis_client
    _redis_client = client


def invalidate_slot_caches(
    slot_id: int | str | None = None,
    org_id: str | None = None,
    unit_id: str | None = None,
    *,
    client=None,
) -> None:
    """Invalidate subscriber binding/negative caches (preserving live LWT unit status)."""
    keys_to_del: list[str] = []
    if slot_id is not None:
        keys_to_del.append(f"slot:status:{slot_id}")

    if unit_id and org_id:
        u_id = str(unit_id)
        o_id = str(org_id)
        keys_to_del.append(f"unit:bind:{o_id}:{u_id}")
        keys_to_del.append(f"unit:neg:{o_id}:{u_id}")

    if not keys_to_del:
        return

    try:
        r = client or get_redis_client()
        r.delete(*keys_to_del)
    except Exception:
        logger.exception("failed to invalidate redis caches: %s", keys_to_del)


def clear_unit_status(unit_id: str | None, *, client=None) -> None:
    """Clear live LWT status hash when a physical unit is explicitly retired or replaced."""
    if not unit_id:
        return
    try:
        r = client or get_redis_client()
        r.delete(f"unit:status:{unit_id}")
    except Exception:
        logger.exception("failed to clear unit status cache for %s", unit_id)
