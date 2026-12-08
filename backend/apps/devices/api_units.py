"""Factory inventory endpoints for registering & managing physical DeviceUnits."""

from __future__ import annotations

import secrets

from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.accounts.platform_gate import (
    HARDWARE_STAFF_ROLES,
    INVENTORY_READ_ROLES,
    staff_denied,
)
from apps.auditing.models import PlatformAuditLog
from apps.common.schemas import CONFLICT_RESPONSE, TAG_PLATFORM, error_responses
from apps.devices.cache import clear_unit_status
from apps.devices.models import DeviceUnit, SensorSlot
from apps.devices.serializers_units import (
    UnitClaimCodeResponseSerializer,
    UnitCredentialResponseSerializer,
    UnitListResponseSerializer,
    UnitReasonSerializer,
    UnitRegisterRequestSerializer,
    UnitRegisterResponseSerializer,
    UnitRetireRequestSerializer,
    UnitRetireResponseSerializer,
)
from apps.mqtt_auth.models import MqttDeviceCredential
from apps.mqtt_auth.services import (
    ensure_unit_user,
    hash_password,
    kick_unit_client,
    revoke_unit_acls,
    sync_unit_acls,
    update_unit_password,
)
from apps.tenants.context import admin_alias

LIST_LIMIT = 200


def _is_infra_unit(unit: DeviceUnit) -> bool:
    hw = (unit.hardware_id or "").strip().lower()
    model = (unit.model or "").strip().upper()
    return hw.startswith("infra:") or model.startswith("INFRA-")


def _audit(request, action: str, unit_id: str, details: dict) -> None:
    PlatformAuditLog.objects.create(
        actor=request.user if request.user.is_authenticated else None,
        action=action,
        target_type="device_unit",
        target_id=unit_id,
        ip_address=request.META.get("REMOTE_ADDR"),
        details=details,
    )


def _unit_out(unit: DeviceUnit, credential_active: bool, slot_id: int | None = None) -> dict:
    return {
        "unit_id": unit.unit_id,
        "hardware_id": unit.hardware_id,
        "state": unit.state,
        "model": unit.model,
        "fw_version": unit.fw_version,
        "batch": unit.batch,
        "slot_id": slot_id,
        "desired_config_version": unit.desired_config_version,
        "applied_config_version": unit.applied_config_version,
        "credential_active": credential_active,
        "created_at": unit.created_at.isoformat() if unit.created_at else None,
        "bound_at": unit.bound_at.isoformat() if unit.bound_at else None,
        "retired_at": unit.retired_at.isoformat() if unit.retired_at else None,
    }


@extend_schema(
    methods=["GET"],
    tags=[TAG_PLATFORM],
    operation_id="list_device_units",
    summary="List factory DeviceUnit inventory",
    parameters=[OpenApiParameter("state", str, OpenApiParameter.QUERY, required=False)],
    responses={200: UnitListResponseSerializer, **error_responses(401, 403)},
)
@extend_schema(
    methods=["POST"],
    tags=[TAG_PLATFORM],
    operation_id="register_device_unit",
    summary="Register a new physical DeviceUnit (mints MQTT credential, claim code, 4 device ACLs)",
    request=UnitRegisterRequestSerializer,
    responses={
        201: UnitRegisterResponseSerializer,
        409: CONFLICT_RESPONSE,
        **error_responses(400, 401, 403),
    },
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def unit_collection(request):
    if request.method == "GET":
        denied = staff_denied(request, INVENTORY_READ_ROLES)
        if denied is not None:
            return denied
        qs = DeviceUnit.objects.order_by("-created_at")
        if request.query_params.get("include_infra") not in {"1", "true"}:
            qs = qs.exclude(hardware_id__istartswith="infra:").exclude(model__istartswith="INFRA-")
        state = request.query_params.get("state")
        if state:
            qs = qs.filter(state=state)
        units = list(qs[:LIST_LIMIT])
        unit_ids = [u.unit_id for u in units]
        active_creds = set(
            MqttDeviceCredential.objects.filter(
                device_id__in=unit_ids, is_active=True
            ).values_list("device_id", flat=True)
        )
        slot_map = dict(
            SensorSlot.objects.using(admin_alias())
            .filter(active_unit_id__in=unit_ids)
            .values_list("active_unit_id", "id")
        )
        rows = [
            _unit_out(u, u.unit_id in active_creds, slot_map.get(u.unit_id))
            for u in units
        ]
        return Response({"units": rows, "count": len(rows)})

    denied = staff_denied(request, HARDWARE_STAFF_ROLES)
    if denied is not None:
        return denied

    serializer = UnitRegisterRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid unit payload", "detail": serializer.errors}, status=400)
    data = serializer.validated_data
    unit_id = data["unit_id"].strip()
    hardware_id = data["hardware_id"].strip()

    if DeviceUnit.objects.filter(unit_id=unit_id).exists():
        return Response({"error": "unit_id already registered"}, status=409)
    if DeviceUnit.objects.filter(hardware_id=hardware_id).exists():
        return Response({"error": "hardware_id already registered"}, status=409)

    mqtt_password = secrets.token_urlsafe(32)
    claim_code = secrets.token_hex(8).upper()

    with transaction.atomic():
        unit = DeviceUnit.objects.create(
            unit_id=unit_id,
            hardware_id=hardware_id,
            claim_code_hash=hash_password(claim_code),
            model=data.get("model") or None,
            fw_version=data.get("fw_version") or None,
            batch=data.get("batch") or None,
            notes=data.get("notes") or None,
            state="REGISTERED",
            created_by=request.user,
        )
        MqttDeviceCredential.objects.update_or_create(
            device_id=unit.unit_id,
            defaults={
                "username": unit.unit_id,
                "password_hash": hash_password(mqtt_password),
                "is_active": True,
                "pending_password_hash": None,
                "pending_since": None,
            },
        )
        acl_result = sync_unit_acls(unit.unit_id, org_id=None)
        _audit(
            request,
            "FACTORY_UNIT_REGISTERED",
            unit.unit_id,
            {"hardware_id": unit.hardware_id, "acl_count": acl_result["synced"]},
        )

    ensure_unit_user(unit.unit_id, mqtt_password)
    return Response(
        {
            "unit": _unit_out(unit, True, None),
            "mqtt_username": unit.unit_id,
            "mqtt_password": mqtt_password,
            "claim_code": claim_code,
        },
        status=201,
    )


@extend_schema(
    tags=[TAG_PLATFORM],
    operation_id="rotate_unit_credential",
    summary="Rotate one-time MQTT broker password for a DeviceUnit",
    parameters=[OpenApiParameter("unit_id", str, OpenApiParameter.PATH)],
    request=UnitReasonSerializer,
    responses={
        200: UnitCredentialResponseSerializer,
        409: CONFLICT_RESPONSE,
        **error_responses(400, 401, 403, 404),
    },
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def unit_credential(request, unit_id: str):
    denied = staff_denied(request, HARDWARE_STAFF_ROLES)
    if denied is not None:
        return denied
    unit = DeviceUnit.objects.filter(unit_id=unit_id).first()
    if unit is None:
        return Response({"error": "unit not found"}, status=404)
    if _is_infra_unit(unit):
        _audit(
            request,
            "FACTORY_UNIT_ROTATE_REJECTED",
            unit.unit_id,
            {"reason": "سرویس داخلی سرور قابل تغییر نیست"},
        )
        return Response({"error": "infrastructure unit cannot be modified"}, status=409)
    if unit.state in {"RETIRED", "REVOKED"}:
        _audit(
            request,
            "FACTORY_UNIT_ROTATE_REJECTED",
            unit.unit_id,
            {"reason": f"وضعیت دستگاه: {unit.state}"},
        )
        return Response({"error": f"unit is {unit.state}"}, status=409)

    new_password = secrets.token_urlsafe(32)
    with transaction.atomic():
        MqttDeviceCredential.objects.update_or_create(
            device_id=unit.unit_id,
            defaults={
                "username": unit.unit_id,
                "password_hash": hash_password(new_password),
                "is_active": True,
                "last_rotated_at": timezone.now(),
            },
        )
        _audit(
            request,
            "FACTORY_UNIT_CREDENTIAL_ROTATED",
            unit.unit_id,
            {"reason": str(request.data.get("reason") or "")},
        )
        transaction.on_commit(lambda uid=unit.unit_id: kick_unit_client(uid))
    update_unit_password(unit.unit_id, new_password)
    return Response(
        {"unit_id": unit.unit_id, "mqtt_username": unit.unit_id, "mqtt_password": new_password}
    )


@extend_schema(
    tags=[TAG_PLATFORM],
    operation_id="reissue_unit_claim_code",
    summary="Re-issue a single-use QR claim code for an unbound DeviceUnit",
    parameters=[OpenApiParameter("unit_id", str, OpenApiParameter.PATH)],
    request=UnitReasonSerializer,
    responses={
        200: UnitClaimCodeResponseSerializer,
        409: CONFLICT_RESPONSE,
        **error_responses(400, 401, 403, 404),
    },
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def unit_claim_code(request, unit_id: str):
    denied = staff_denied(request, HARDWARE_STAFF_ROLES)
    if denied is not None:
        return denied
    unit = DeviceUnit.objects.filter(unit_id=unit_id).first()
    if unit is None:
        return Response({"error": "unit not found"}, status=404)
    if _is_infra_unit(unit):
        _audit(
            request,
            "FACTORY_UNIT_CLAIM_REJECTED",
            unit.unit_id,
            {"reason": "سرویس داخلی سرور قابل تغییر نیست"},
        )
        return Response({"error": "infrastructure unit cannot be modified"}, status=409)
    if unit.state != "REGISTERED":
        _audit(
            request,
            "FACTORY_UNIT_CLAIM_REJECTED",
            unit.unit_id,
            {"reason": f"وضعیت دستگاه: {unit.state}"},
        )
        return Response({"error": f"cannot reissue claim code in state {unit.state}"}, status=409)

    claim_code = secrets.token_hex(8).upper()
    with transaction.atomic():
        unit.claim_code_hash = hash_password(claim_code)
        unit.claimed_at = None
        unit.save(update_fields=["claim_code_hash", "claimed_at"])
        _audit(
            request,
            "FACTORY_UNIT_CLAIM_CODE_REISSUED",
            unit.unit_id,
            {"reason": str(request.data.get("reason") or "")},
        )
    return Response({"unit_id": unit.unit_id, "claim_code": claim_code})


@extend_schema(
    tags=[TAG_PLATFORM],
    operation_id="retire_device_unit",
    summary="Permanently retire a DeviceUnit and revoke its EMQX credentials & ACLs",
    parameters=[OpenApiParameter("unit_id", str, OpenApiParameter.PATH)],
    request=UnitRetireRequestSerializer,
    responses={
        200: UnitRetireResponseSerializer,
        409: CONFLICT_RESPONSE,
        **error_responses(400, 401, 403, 404),
    },
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def unit_retire(request, unit_id: str):
    denied = staff_denied(request, HARDWARE_STAFF_ROLES)
    if denied is not None:
        return denied
    reason = str(request.data.get("reason") or "").strip()
    if not reason:
        return Response({"error": "reason required"}, status=400)

    unit = DeviceUnit.objects.filter(unit_id=unit_id).first()
    if unit is None:
        return Response({"error": "unit not found"}, status=404)
    if _is_infra_unit(unit):
        _audit(
            request,
            "FACTORY_UNIT_RETIRE_REJECTED",
            unit.unit_id,
            {"reason": "سرویس داخلی سرور قابل بازنشستگی نیست"},
        )
        return Response({"error": "infrastructure unit cannot be modified"}, status=409)
    if unit.state == "BOUND":
        _audit(
            request,
            "FACTORY_UNIT_RETIRE_REJECTED",
            unit.unit_id,
            {"reason": "دستگاه به جایگاه فعال متصل است"},
        )
        return Response({"error": "unit is BOUND to a SensorSlot — use replace-unit first"}, status=409)

    now = timezone.now()
    with transaction.atomic():
        unit.state = "RETIRED"
        unit.retired_at = now
        unit.claim_code_hash = None
        unit.save(update_fields=["state", "retired_at", "claim_code_hash"])
        MqttDeviceCredential.objects.filter(device_id=unit.unit_id).update(is_active=False)
        revoke_unit_acls(unit.unit_id, keep_device_lane=False)
        transaction.on_commit(lambda uid=unit.unit_id: kick_unit_client(uid))
        _audit(request, "FACTORY_UNIT_RETIRED", unit.unit_id, {"reason": reason})
    clear_unit_status(unit.unit_id)

    return Response(
        {"unit_id": unit.unit_id, "state": unit.state, "retired_at": now.isoformat()}
    )
