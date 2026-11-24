"""Authoritative Redis and Django cache invalidation for Parsense SensorSlot & DeviceUnit."""

from __future__ import annotations

import logging
import os

import redis
from django.core.cache import cache

logger = logging.getLogger(__name__)

SLOT_STATUS_CACHE_KEY = "slot:status:{slot_id}"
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
    """Invalidate subscriber binding/negative/status caches and Django slot status cache."""
    keys_to_del: list[str] = []
    if slot_id is not None:
        s_id = str(slot_id)
        try:
            cache.delete(SLOT_STATUS_CACHE_KEY.format(slot_id=s_id))
        except Exception:
            logger.exception("failed to invalidate django status cache for slot %s", s_id)
        keys_to_del.append(f"slot:status:{s_id}")

    if unit_id:
        u_id = str(unit_id)
        keys_to_del.append(f"unit:status:{u_id}")
        if org_id:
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
