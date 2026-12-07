"""Consecutive Auto-RoC Live lockout (`max_s`) WARNING handling."""

from __future__ import annotations

from django.db import transaction

from apps.accounts.system import get_system_user
from apps.alerts.services.firing import fire_or_keep_alert, resolve_active_alerts
from apps.alerts.services.mutes import is_slot_muted
from apps.alerts.services.redis_keys import (
    config_int,
    get_redis_client,
    live_lockout_last_sid_key,
    live_lockout_notify_cooldown_key,
    live_lockout_streak_key,
)
from apps.auditing.models import AccountActivityLog
from apps.devices.models import SensorSlot
from apps.tenants.context import tenant_context

_METRIC_FA = {
    "temp": "دما",
    "humidity": "رطوبت",
    "pressure": "فشار",
}


def handle_live_session_ended(
    *,
    org_id: str,
    slot_id: int,
    reason: str | None,
    sid: str = "",
    trig: str = "",
    redis_client=None,
) -> dict:
    """Track consecutive `max_s` Live lockouts; fire non-escalating WARNING on 2nd in a row."""
    r = redis_client or get_redis_client()
    threshold = max(1, config_int("live_lockout_consecutive_threshold", 2))
    notify_cooldown = max(60, config_int("live_lockout_notify_cooldown_sec", 3600))
    streak_ttl = max(600, config_int("live_lockout_streak_ttl_sec", 14400))

    clean_sid = str(sid or "").strip()
    sid_key = live_lockout_last_sid_key(slot_id) if clean_sid else None
    if sid_key and r.get(sid_key) == clean_sid:
        return {"action": "duplicate", "streak": None, "fired": False}

    def _mark_sid() -> None:
        if sid_key:
            r.set(sid_key, clean_sid, ex=streak_ttl)

    norm_reason = str(reason or "").strip().lower()
    skey = live_lockout_streak_key(slot_id)

    if norm_reason != "max_s":
        if norm_reason in {"disconnect", "error", "fault", "offline"}:
            _mark_sid()
            return {"action": "ignored", "streak": None, "fired": False, "resolved": 0}
        r.delete(skey)
        resolved = resolve_active_alerts(
            org_id=org_id,
            slot_id=slot_id,
            alert_type="LIVE_LOCKOUT",
            reason="live_settled",
        )
        _mark_sid()
        return {"action": "reset", "streak": 0, "fired": False, "resolved": resolved}

    streak = int(r.incr(skey))
    r.expire(skey, streak_ttl)
    if streak < threshold:
        _mark_sid()
        return {"action": "counted", "streak": streak, "fired": False}

    with tenant_context(org_id):
        slot = (
            SensorSlot.objects.filter(org_id=org_id, pk=slot_id)
            .values("name", "group_id")
            .first()
        )
        slot_name = slot["name"] if slot else f"#{slot_id}"
        group_id = slot["group_id"] if slot else None
        if is_slot_muted(org_id, slot_id, group_id=group_id):
            _mark_sid()
            return {"action": "muted", "streak": streak, "fired": False}

    ckey = live_lockout_notify_cooldown_key(slot_id)
    if r.get(ckey):
        _mark_sid()
        return {"action": "cooldown", "streak": streak, "fired": False}

    metric_fa = _METRIC_FA.get(str(trig or "").strip().lower())
    trig_part = f" (پارامتر {metric_fa})" if metric_fa else ""
    msg = (
        f"نوسان پیوسته در «{slot_name}»{trig_part} باعث بلاک شدن متوالی حالت Live "
        f"({streak} بار پیاپی) شد؛ لطفاً محیط یا محل نصب سنسور را بررسی کنید."
    )

    alert, created = fire_or_keep_alert(
        org_id=org_id,
        slot_id=slot_id,
        alert_type="LIVE_LOCKOUT",
        metric_code=None,
        severity="WARNING",
        message=msg,
    )
    if created:
        r.set(ckey, "1", ex=notify_cooldown)
        with transaction.atomic(), tenant_context(org_id):
            AccountActivityLog.objects.create(
                actor=get_system_user(),
                org_id=org_id,
                group_id=group_id,
                slot_id=slot_id,
                action="LIVE_LOCKOUT_WARNING",
                details={
                    "streak": streak,
                    "sid": clean_sid,
                    "trig": trig or None,
                    "alert_id": str(alert.alert_id),
                },
            )
    _mark_sid()
    return {
        "action": "fired" if created else "already_active",
        "streak": streak,
        "fired": created,
    }
