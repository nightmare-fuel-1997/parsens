"""Threshold cache builder & profile application helpers."""

from __future__ import annotations

import json

from django.db import transaction
from django.utils import timezone

from apps.alerts.models import SlotThreshold, ThresholdProfile
from apps.alerts.services.redis_keys import get_redis_client, slot_threshold_key
from apps.tenants.context import admin_alias, tenant_context


def serialize_slot_thresholds(slot_id: int) -> list[dict]:
    rows = SlotThreshold.objects.filter(slot_id=slot_id, is_enabled=True).order_by("metric_code")
    return [
        {
            "metric_code": r.metric_code,
            "min_value": r.min_value,
            "max_value": r.max_value,
            "breach_duration_sec": r.breach_duration_sec,
            "hysteresis": r.hysteresis,
            "severity": r.severity,
        }
        for r in rows
    ]


def refresh_slot_threshold_cache(slot_id: int, org_id: str | None = None, *, redis_client=None) -> list[dict]:
    r = redis_client or get_redis_client()
    if org_id:
        with tenant_context(org_id):
            rules = serialize_slot_thresholds(slot_id)
    else:
        rules = serialize_slot_thresholds(slot_id)
    r.set(slot_threshold_key(slot_id), json.dumps(rules), ex=86400)
    return rules


def get_cached_slot_thresholds(slot_id: int, org_id: str, *, redis_client=None) -> list[dict]:
    r = redis_client or get_redis_client()
    raw = r.get(slot_threshold_key(slot_id))
    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                return data
        except (TypeError, ValueError):
            pass
    return refresh_slot_threshold_cache(slot_id, org_id, redis_client=r)


def refresh_all_thresholds_cache(*, redis_client=None) -> int:
    r = redis_client or get_redis_client()
    alias = admin_alias()
    rows = (
        SlotThreshold.objects.using(alias)
        .filter(is_enabled=True)
        .order_by("slot_id", "metric_code")
    )
    by_slot: dict[int, list[dict]] = {}
    for row in rows:
        by_slot.setdefault(row.slot_id, []).append(
            {
                "metric_code": row.metric_code,
                "min_value": row.min_value,
                "max_value": row.max_value,
                "breach_duration_sec": row.breach_duration_sec,
                "hysteresis": row.hysteresis,
                "severity": row.severity,
            }
        )
    for sid, rules in by_slot.items():
        r.set(slot_threshold_key(sid), json.dumps(rules), ex=86400)
    return len(by_slot)


def apply_profile_to_slot(profile: ThresholdProfile, slot, *, actor=None) -> list[SlotThreshold]:
    """Apply a ThresholdProfile's rules onto a SensorSlot as SlotThreshold rows."""
    rules = profile.rules or {}
    now = timezone.now()
    updated: list[SlotThreshold] = []
    with transaction.atomic():
        for metric_code, cfg in rules.items():
            if metric_code not in {"temp", "humidity", "pressure"} or not isinstance(cfg, dict):
                continue
            obj, _ = SlotThreshold.objects.update_or_create(
                org_id=slot.org_id,
                slot=slot,
                metric_code=metric_code,
                defaults={
                    "profile": profile,
                    "min_value": cfg.get("min_value"),
                    "max_value": cfg.get("max_value"),
                    "breach_duration_sec": cfg.get("breach_duration_sec"),
                    "hysteresis": cfg.get("hysteresis"),
                    "severity": cfg.get("severity") or "CRITICAL",
                    "is_enabled": bool(cfg.get("is_enabled", True)),
                    "updated_by": actor,
                    "updated_at": now,
                },
            )
            updated.append(obj)
    refresh_slot_threshold_cache(slot.id, str(slot.org_id))
    return updated
