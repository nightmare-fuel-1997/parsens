"""Provisioning & command orchestration services."""

from __future__ import annotations

import logging
from datetime import timedelta
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from apps.accounts.system import get_system_user
from apps.auditing.models import AccountActivityLog
from apps.devices.cache import invalidate_slot_caches
from apps.devices.models import DeviceUnit, SensorSlot
from apps.mqtt_auth.publisher import PacketTooLargeError, publish
from apps.mqtt_auth.services import kick_unit_client, revoke_unit_acls, sync_unit_acls
from apps.provisioning import desired_state, topics
from apps.provisioning.models import DeviceCommand
from apps.tenants.context import admin_alias, tenant_context

logger = logging.getLogger(__name__)
_MAX_INT32 = 2_147_483_647


def _strip_null_bytes(val):
    if isinstance(val, str):
        return val.replace("\x00", "")
    if isinstance(val, dict):
        return {_strip_null_bytes(k): _strip_null_bytes(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_strip_null_bytes(item) for item in val]
    return val


class ProvisioningConflictError(ValueError):
    """Raised when a provisioning transition violates the allowed state matrix."""


def _default_cmd_ttl_sec() -> int:
    from apps.system_config.services import get_config_int

    return get_config_int("cmd_timeout_ttl_sec", 300, minimum=30)


def publish_desired_config_for_slot(slot: SensorSlot) -> bool:
    """Publish retained compact config document to `d/{unit_id}/cfg`."""
    if not slot.active_unit_id:
        return False
    unit = slot.active_unit
    doc = desired_state.build_desired_cfg(slot, unit)
    return publish(topics.desired_cfg_topic(unit.unit_id), doc, retain=True, qos=1)


def issue_command(
    slot: SensorSlot,
    *,
    action: str,
    params: dict | None = None,
    actor=None,
    ttl_sec: int | None = None,
) -> tuple[DeviceCommand, bool]:
    """Persist a DeviceCommand and publish compact payload onto `d/{unit_id}/cmd`."""
    if not slot.active_unit_id:
        raise ProvisioningConflictError("slot has no active DeviceUnit bound")
    if slot.provisioning_status == "DECOMMISSIONED":
        raise ProvisioningConflictError("cannot send command to DECOMMISSIONED slot")

    ttl = ttl_sec if ttl_sec is not None else _default_cmd_ttl_sec()
    expires_at = timezone.now() + timedelta(seconds=ttl)
    cmd = DeviceCommand.objects.create(
        org_id=slot.org_id,
        slot=slot,
        unit_id=slot.active_unit_id,
        action=action,
        params=params or {},
        status="SENT",
        issued_by=actor,
        expires_at=expires_at,
    )
    payload = desired_state.build_command_payload(cmd)
    try:
        published = publish(topics.command_topic(slot.active_unit_id), payload, retain=False, qos=1)
    except PacketTooLargeError:
        cmd.status = "FAILED"
        cmd.error_detail = "packet exceeds 1.5KB firmware buffer ceiling"
        cmd.completed_at = timezone.now()
        cmd.save(update_fields=["status", "error_detail", "completed_at"])
        raise

    if actor is not None:
        AccountActivityLog.objects.create(
            actor=actor,
            org_id=slot.org_id,
            group_id=slot.group_id,
            slot=slot,
            action="DEVICE_COMMAND_ISSUED",
            details={"command_id": str(cmd.command_id), "action": action, "published": published},
        )
    return cmd, published


def handle_reported_message(unit_id: str, payload: dict) -> dict:
    """Process `d/{unit_id}/rep`: update config convergence and auto-promote PENDING -> PROVISIONED."""
    now = timezone.now()
    alias = admin_alias()
    unit = DeviceUnit.objects.using(alias).filter(unit_id=unit_id).first()
    if unit is None:
        return {"handled": False, "reason": "unknown_unit"}

    cv = payload.get("cv")
    status = str(payload.get("st") or "").upper()
    try:
        cv_int = int(cv) if cv is not None else None
    except (TypeError, ValueError):
        cv_int = None
    if cv_int is not None and not (0 <= cv_int <= _MAX_INT32):
        cv_int = None

    slot = SensorSlot.objects.using(alias).filter(active_unit_id=unit_id).first()
    if slot is None:
        # Unbound factory device reporting config state
        update_fields = ["last_reported_at"]
        unit.last_reported_at = now
        if (
            status == "APPLIED"
            and cv_int is not None
            and unit.applied_config_version < cv_int <= unit.desired_config_version
        ):
            unit.applied_config_version = cv_int
            update_fields.append("applied_config_version")
        unit.save(update_fields=update_fields)
        return {"handled": True, "promoted": False}

    promoted = False
    with transaction.atomic(), tenant_context(slot.org_id):
        locked_slot = SensorSlot.objects.select_for_update().get(pk=slot.id)
        locked_unit = DeviceUnit.objects.select_for_update().get(unit_id=unit_id)
        if locked_slot.active_unit_id != unit_id or locked_unit.state != "BOUND":
            return {"handled": True, "promoted": False}
        locked_unit.last_reported_at = now
        unit_fields = ["last_reported_at"]
        if (
            status == "APPLIED"
            and cv_int is not None
            and locked_unit.applied_config_version <= cv_int <= locked_unit.desired_config_version
        ):
            locked_unit.applied_config_version = cv_int
            unit_fields.append("applied_config_version")
        locked_unit.save(update_fields=unit_fields)

        if (
            status == "APPLIED"
            and cv_int is not None
            and cv_int >= locked_unit.desired_config_version
            and locked_slot.provisioning_status == "PENDING_INSTALLATION"
        ):
            locked_slot.provisioning_status = "PROVISIONED"
            locked_slot.save(update_fields=["provisioning_status"])
            sync_unit_acls(unit_id, org_id=str(locked_slot.org_id))
            AccountActivityLog.objects.create(
                actor=get_system_user(),
                org_id=locked_slot.org_id,
                group_id=locked_slot.group_id,
                slot=locked_slot,
                action="SLOT_PROVISIONED_AUTO",
                details={"unit_id": unit_id, "cv": cv_int},
            )
            promoted = True

    if promoted:
        invalidate_slot_caches(slot_id=slot.id, org_id=str(slot.org_id), unit_id=unit_id)
    return {"handled": True, "promoted": promoted}


def handle_command_ack(unit_id: str, payload: dict) -> dict:
    """Process `d/{unit_id}/ack` (`ACK` / `SUCCESS` / `FAILED` / `EXPIRED`) and store DIAG metrics."""
    cid = str(payload.get("cid") or "").strip()
    st = str(payload.get("st") or "").upper()
    if not cid or st not in {"ACK", "SUCCESS", "FAILED", "EXPIRED"}:
        return {"handled": False, "reason": "invalid_ack"}
    try:
        cid = str(UUID(cid))
    except (ValueError, TypeError):
        return {"handled": False, "reason": "invalid_ack"}

    now = timezone.now()
    alias = admin_alias()
    cmd_meta = (
        DeviceCommand.objects.using(alias)
        .filter(command_id=cid, unit_id=unit_id)
        .values("org_id", "action", "slot_id")
        .first()
    )
    if cmd_meta is None:
        return {"handled": False, "reason": "unknown_command"}

    with transaction.atomic(), tenant_context(cmd_meta["org_id"]):
        cmd = DeviceCommand.objects.select_for_update().get(command_id=cid)
        if cmd.status in {"SUCCESS", "FAILED", "TIMED_OUT", "EXPIRED"}:
            return {
                "handled": False,
                "command_id": cid,
                "status": cmd.status,
                "reason": "already_terminal",
            }
        if st == "ACK":
            if cmd.status == "SENT":
                cmd.status = "ACK"
                cmd.ack_at = now
                cmd.save(update_fields=["status", "ack_at"])
        else:
            cmd.status = st
            cmd.completed_at = now
            res = payload.get("res")
            if isinstance(res, dict):
                res = _strip_null_bytes(res)
                cmd.result = res
            err = payload.get("err")
            if err:
                cmd.error_detail = _strip_null_bytes(str(err))
            cmd.save(update_fields=["status", "completed_at", "result", "error_detail"])

            if st == "SUCCESS" and cmd.action == "DIAG" and isinstance(res, dict):
                unit_fields = ["last_diag", "last_diag_at"]
                unit = DeviceUnit.objects.select_for_update().get(unit_id=unit_id)
                unit.last_diag = res
                unit.last_diag_at = now
                if isinstance(res.get("fw"), str) and res["fw"]:
                    unit.fw_version = _strip_null_bytes(res["fw"])[:50]
                    unit_fields.append("fw_version")
                unit.save(update_fields=unit_fields)

    return {"handled": True, "command_id": cid, "status": st}


def suspend_slot(slot: SensorSlot, *, actor, reason: str = "") -> SensorSlot:
    if slot.provisioning_status != "PROVISIONED":
        raise ProvisioningConflictError(
            f"cannot suspend slot in status {slot.provisioning_status}; must be PROVISIONED"
        )
    with transaction.atomic():
        slot.previous_provisioning_status = slot.provisioning_status
        slot.provisioning_status = "SUSPENDED"
        slot.save(update_fields=["previous_provisioning_status", "provisioning_status"])
        if slot.active_unit_id:
            revoke_unit_acls(slot.active_unit_id, keep_device_lane=True)
            transaction.on_commit(lambda uid=slot.active_unit_id: kick_unit_client(uid))
        AccountActivityLog.objects.create(
            actor=actor,
            org_id=slot.org_id,
            group_id=slot.group_id,
            slot=slot,
            action="PROVISIONING_STATUS_CHANGED",
            details={"old": "PROVISIONED", "new": "SUSPENDED", "reason": reason},
        )
    invalidate_slot_caches(
        slot_id=slot.id, org_id=str(slot.org_id), unit_id=slot.active_unit_id
    )
    return slot


def resume_slot(slot: SensorSlot, *, actor, reason: str = "") -> SensorSlot:
    if slot.provisioning_status != "SUSPENDED":
        raise ProvisioningConflictError(
            f"cannot resume slot in status {slot.provisioning_status}; must be SUSPENDED"
        )
    target = slot.previous_provisioning_status or "PROVISIONED"
    with transaction.atomic():
        slot.provisioning_status = target
        slot.previous_provisioning_status = None
        slot.save(update_fields=["provisioning_status", "previous_provisioning_status"])
        if slot.active_unit_id:
            sync_unit_acls(slot.active_unit_id, org_id=str(slot.org_id))
        AccountActivityLog.objects.create(
            actor=actor,
            org_id=slot.org_id,
            group_id=slot.group_id,
            slot=slot,
            action="PROVISIONING_STATUS_CHANGED",
            details={"old": "SUSPENDED", "new": target, "reason": reason},
        )
    invalidate_slot_caches(
        slot_id=slot.id, org_id=str(slot.org_id), unit_id=slot.active_unit_id
    )
    return slot
