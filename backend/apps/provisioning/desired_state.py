"""Compact wire payload builders complying with STM32 1.5 KB UART buffer budget."""

from __future__ import annotations

from django.utils import timezone

from apps.devices.models import DeviceUnit, SensorSlot, effective_roc_config


def build_desired_cfg(slot: SensorSlot, unit: DeviceUnit, *, now_ts: int | None = None) -> dict:
    """Build compact full-document config (< 250 B) for `d/{unit_id}/cfg`."""
    eff = effective_roc_config(slot.roc_config)
    return {
        "v": 1,
        "cv": int(unit.desired_config_version),
        "uid": unit.unit_id,
        "org": str(slot.org_id),
        "intv": int(slot.report_interval_sec),
        "roc": {
            "en": eff["enabled"],
            "th": eff["thresholds"],
            "ex": eff["exit_ratio"],
            "hold": eff["settling_hold_sec"],
            "max_s": eff["max_live_duration_sec"],
            "cool": eff["lockout_cooldown_sec"],
        },
        "ts": int(now_ts if now_ts is not None else timezone.now().timestamp()),
    }


def build_command_payload(command) -> dict:
    """Build compact command frame (~110 B) for `d/{unit_id}/cmd`."""
    return {
        "v": 1,
        "cid": str(command.command_id),
        "act": command.action,
        "p": command.params or {},
        "exp": int(command.expires_at.timestamp()),
    }
