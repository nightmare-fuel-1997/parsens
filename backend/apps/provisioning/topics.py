"""Canonical literal MQTT topic builders for Parsense device and tenant lanes."""

from __future__ import annotations


def desired_cfg_topic(unit_id: str) -> str:
    return f"d/{unit_id}/cfg"


def command_topic(unit_id: str) -> str:
    return f"d/{unit_id}/cmd"


def reported_topic(unit_id: str) -> str:
    return f"d/{unit_id}/rep"


def command_ack_topic(unit_id: str) -> str:
    return f"d/{unit_id}/ack"


def telemetry_topic(org_id: str, unit_id: str) -> str:
    return f"{org_id}/p/{unit_id}/t"


def live_topic(org_id: str, unit_id: str) -> str:
    return f"{org_id}/p/{unit_id}/live"


def status_topic(org_id: str, unit_id: str) -> str:
    return f"{org_id}/p/{unit_id}/st"
