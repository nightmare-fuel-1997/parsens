"""Handlers for device status/LWT, config report (`rep`), and command ACK (`ack`)."""

from __future__ import annotations

import logging
import time

from apps.provisioning.services import handle_command_ack, handle_reported_message

logger = logging.getLogger(__name__)


def handle_status_message(redis_client, org_id: str, unit_id: str, payload: dict) -> dict:
    """Record unit ONLINE / OFFLINE (LWT) connectivity status in Redis."""
    st = str(payload.get("st") or "").upper()
    if st not in {"ONLINE", "OFFLINE"}:
        return {"handled": False, "reason": "invalid_status"}

    now_ts = int(time.time())
    key = f"unit:status:{unit_id}"
    redis_client.hset(
        key,
        mapping={
            "state": st,
            "org_id": str(org_id),
            "updated_at": str(now_ts),
        },
    )
    return {"handled": True, "state": st}


def dispatch_reported_message(unit_id: str, payload: dict) -> dict:
    """Delegate `d/{unit_id}/rep` to provisioning convergence service."""
    return handle_reported_message(unit_id, payload)


def dispatch_command_ack(unit_id: str, payload: dict) -> dict:
    """Delegate `d/{unit_id}/ack` to provisioning ACK & DIAG persistence."""
    return handle_command_ack(unit_id, payload)
