"""REST API endpoints for SensorGroups, SensorSlots, RoC config, Replace-Unit & Photos."""

from __future__ import annotations

import os
from uuid import uuid4

from django.conf import settings
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Count
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

_ALLOWED_PHOTO_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
_MAX_PHOTO_BYTES = 5 * 1024 * 1024

from apps.accounts.permissions import (
    _claims,
    can_access_group,
    can_access_slot,
    scoped_groups,
    scoped_slots,
)
from apps.auditing.models import AccountActivityLog, PlatformAuditLog
from apps.common.schemas import CONFLICT_RESPONSE, TAG_DEVICES, error_responses
from apps.devices.cache import clear_unit_status, invalidate_slot_caches
from apps.devices.models import (
    DevicePhoto,
    DeviceUnit,
    SensorGroup,
    SensorHardwareHistory,
    SensorSlot,
    effective_roc_config,
)
from apps.devices.serializers import (
    DevicePhotoCreateSerializer,
    DevicePhotoOutSerializer,
    HardwareHistoryOutSerializer,
    ReplaceUnitRequestSerializer,
    ReplaceUnitResponseSerializer,
    RocConfigResponseSerializer,
    RocConfigUpdateSerializer,
    SensorGroupCreateSerializer,
    SensorGroupOutSerializer,
    SensorGroupUpdateSerializer,
    SensorSlotCreateSerializer,
    SensorSlotOutSerializer,
    SensorSlotUpdateSerializer,
)
from apps.mqtt_auth.models import MqttDeviceCredential
from apps.mqtt_auth.services import revoke_unit_acls, sync_unit_acls, verify_password


def _org_and_roles(request) -> tuple[str | None, set[str], dict]:
    claims = _claims(request)
    return claims.get("org_id"), set(claims.get("roles", [])), claims


def _has_staff_session(request, claims: dict) -> bool:
    return bool(
        request.user.is_authenticated
        and request.user.is_platform_staff
        and not request.user.is_superuser
        and (claims.get("support_session") or claims.get("installer_session"))
    )


def _group_out(group: SensorGroup, slot_count: int | None = None) -> dict:
    return {
        "id": group.id,
        "org_id": str(group.org_id),
        "name": group.name,
        "code": group.code,
        "description": group.description,
        "slot_count": slot_count if slot_count is not None else getattr(group, "slot_count", 0),
        "created_at": group.created_at.isoformat() if group.created_at else None,
    }


def _slot_out(slot: SensorSlot) -> dict:
    unit = slot.active_unit
    return {
        "id": slot.id,
        "org_id": str(slot.org_id),
        "group_id": slot.group_id,
        "group_name": slot.group.name if slot.group else None,
        "name": slot.name,
        "code": slot.code,
        "location_note": slot.location_note,
        "active_unit_id": unit.unit_id if unit else None,
        "hardware_id": unit.hardware_id if unit else None,
        "provisioning_status": slot.provisioning_status,
        "supported_metrics": list(slot.supported_metrics or ["temp", "humidity"]),
        "report_interval_sec": slot.report_interval_sec,
        "roc_config": effective_roc_config(slot.roc_config),
        "last_diag": unit.last_diag if unit else None,
        "last_diag_at": unit.last_diag_at.isoformat() if (unit and unit.last_diag_at) else None,
        "created_at": slot.created_at.isoformat() if slot.created_at else None,
    }


# ---------------------------------------------------------------------------
# SensorGroups
# ---------------------------------------------------------------------------


@extend_schema(
    methods=["GET"],
    tags=[TAG_DEVICES],
    operation_id="list_sensor_groups",
    summary="List SensorGroups visible to caller",
    responses={200: SensorGroupOutSerializer(many=True), **error_responses(401, 403)},
)
@extend_schema(
    methods=["POST"],
    tags=[TAG_DEVICES],
    operation_id="create_sensor_group",
    summary="Create a SensorGroup (owner-only)",
    request=SensorGroupCreateSerializer,
    responses={201: SensorGroupOutSerializer, 409: CONFLICT_RESPONSE, **error_responses(400, 401, 403)},
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def groups_collection(request):
    org_id, roles, claims = _org_and_roles(request)
    if not org_id:
        return Response({"error": "no active org"}, status=403)

    if request.method == "GET":
        is_staff_sess = _has_staff_session(request, claims)
        if not roles and not is_staff_sess:
            return Response({"error": "forbidden"}, status=403)
        qs = None if is_staff_sess else scoped_groups(request.user, org_id)
        if qs is None:
            qs = SensorGroup.objects.filter(org_id=org_id)
        qs = qs.annotate(slot_count=Count("slots")).order_by("name", "id")
        return Response([_group_out(g) for g in qs])

    if "owner" not in roles:
        return Response({"error": "only org owner may create groups"}, status=403)

    serializer = SensorGroupCreateSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid group payload", "detail": serializer.errors}, status=400)
    data = serializer.validated_data
    name = data["name"].strip()
    if SensorGroup.objects.filter(org_id=org_id, name=name).exists():
        return Response({"error": "group with this name already exists"}, status=409)

    with transaction.atomic():
        group = SensorGroup.objects.create(
            org_id=org_id,
            name=name,
            code=(data.get("code") or "").strip() or None,
            description=(data.get("description") or "").strip() or None,
            created_by=request.user,
        )
        AccountActivityLog.objects.create(
            actor=request.user,
            org_id=org_id,
            group=group,
            action="SENSOR_GROUP_CREATED",
            ip_address=request.META.get("REMOTE_ADDR"),
            details={"name": group.name},
        )
    return Response(_group_out(group, slot_count=0), status=201)


@extend_schema(
    methods=["GET"],
    tags=[TAG_DEVICES],
    operation_id="get_sensor_group",
    parameters=[OpenApiParameter("group_id", int, OpenApiParameter.PATH)],
    responses={200: SensorGroupOutSerializer, **error_responses(401, 403, 404)},
)
@extend_schema(
    methods=["PATCH"],
    tags=[TAG_DEVICES],
    operation_id="update_sensor_group",
    parameters=[OpenApiParameter("group_id", int, OpenApiParameter.PATH)],
    request=SensorGroupUpdateSerializer,
    responses={200: SensorGroupOutSerializer, 409: CONFLICT_RESPONSE, **error_responses(400, 401, 403, 404)},
)
@extend_schema(
    methods=["DELETE"],
    tags=[TAG_DEVICES],
    operation_id="delete_sensor_group",
    parameters=[OpenApiParameter("group_id", int, OpenApiParameter.PATH)],
    responses={204: None, 409: CONFLICT_RESPONSE, **error_responses(401, 403, 404)},
)
@api_view(["GET", "PATCH", "DELETE"])
@permission_classes([IsAuthenticated])
def group_detail(request, group_id: int):
    org_id, roles, _ = _org_and_roles(request)
    if not org_id:
        return Response({"error": "no active org"}, status=403)
    group = SensorGroup.objects.filter(org_id=org_id, pk=group_id).first()
    if group is None or not can_access_group(request.user, org_id, group_id):
        return Response({"error": "group not found"}, status=404)

    if request.method == "GET":
        slot_count = SensorSlot.objects.filter(org_id=org_id, group=group).count()
        return Response(_group_out(group, slot_count=slot_count))

    if "owner" not in roles or not can_access_group(
        request.user, org_id, group_id, min_role="owner"
    ):
        return Response({"error": "only org owner may modify or delete groups"}, status=403)

    if request.method == "DELETE":
        if SensorSlot.objects.filter(org_id=org_id, group=group).exists():
            return Response({"error": "group still contains sensor slots"}, status=409)
        with transaction.atomic():
            AccountActivityLog.objects.create(
                actor=request.user,
                org_id=org_id,
                group=None,
                action="SENSOR_GROUP_DELETED",
                ip_address=request.META.get("REMOTE_ADDR"),
                details={"group_id": group.id, "name": group.name},
            )
            group.delete()
        return Response(status=204)

    serializer = SensorGroupUpdateSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid update", "detail": serializer.errors}, status=400)
    data = serializer.validated_data
    update_fields = []
    if "name" in data:
        new_name = data["name"].strip()
        if SensorGroup.objects.filter(org_id=org_id, name=new_name).exclude(pk=group.pk).exists():
            return Response({"error": "group name already exists"}, status=409)
        group.name = new_name
        update_fields.append("name")
    if "code" in data:
        group.code = (data["code"] or "").strip() or None
        update_fields.append("code")
    if "description" in data:
        group.description = (data["description"] or "").strip() or None
        update_fields.append("description")
    if update_fields:
        group.save(update_fields=update_fields)
    slot_count = SensorSlot.objects.filter(org_id=org_id, group=group).count()
    return Response(_group_out(group, slot_count=slot_count))


# ---------------------------------------------------------------------------
# SensorSlots
# ---------------------------------------------------------------------------


@extend_schema(
    methods=["GET"],
    tags=[TAG_DEVICES],
    operation_id="list_sensor_slots",
    summary="List SensorSlots visible to caller",
    parameters=[OpenApiParameter("group_id", int, OpenApiParameter.QUERY, required=False)],
    responses={200: SensorSlotOutSerializer(many=True), **error_responses(401, 403)},
)
@extend_schema(
    methods=["POST"],
    tags=[TAG_DEVICES],
    operation_id="create_sensor_slot",
    summary="Create a new logical SensorSlot (owner or installer)",
    request=SensorSlotCreateSerializer,
    responses={201: SensorSlotOutSerializer, 409: CONFLICT_RESPONSE, **error_responses(400, 401, 403)},
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def slots_collection(request):
    org_id, roles, claims = _org_and_roles(request)
    if not org_id:
        return Response({"error": "no active org"}, status=403)

    if request.method == "GET":
        if not roles and not _has_staff_session(request, claims):
            return Response({"error": "forbidden"}, status=403)
        qs = None if _has_staff_session(request, claims) else scoped_slots(request.user, org_id)
        if qs is None:
            qs = SensorSlot.objects.filter(org_id=org_id)
        qs = qs.select_related("group", "active_unit").order_by("id")
        group_id = request.query_params.get("group_id")
        if group_id is not None:
            qs = qs.filter(group_id=group_id)
        return Response([_slot_out(s) for s in qs])

    if "owner" not in roles and not _has_staff_session(request, claims):
        return Response({"error": "only org owner or platform installer may create slots"}, status=403)

    serializer = SensorSlotCreateSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid slot payload", "detail": serializer.errors}, status=400)
    data = serializer.validated_data
    name = data["name"].strip()
    if SensorSlot.objects.filter(org_id=org_id, name=name).exists():
        return Response({"error": "slot with this name already exists"}, status=409)

    group = None
    if data.get("group_id") is not None:
        group = SensorGroup.objects.filter(org_id=org_id, pk=data["group_id"]).first()
        if group is None:
            return Response({"error": "group not found in org"}, status=400)

    with transaction.atomic():
        slot = SensorSlot.objects.create(
            org_id=org_id,
            group=group,
            name=name,
            code=(data.get("code") or "").strip() or None,
            location_note=(data.get("location_note") or "").strip() or None,
            report_interval_sec=data.get("report_interval_sec", 60),
            created_by=request.user,
        )
        AccountActivityLog.objects.create(
            actor=request.user,
            org_id=org_id,
            group=group,
            slot=slot,
            action="SENSOR_SLOT_CREATED",
            ip_address=request.META.get("REMOTE_ADDR"),
            details={"name": slot.name},
        )
    slot = SensorSlot.objects.select_related("group", "active_unit").get(pk=slot.pk)
    return Response(_slot_out(slot), status=201)


@extend_schema(
    methods=["GET"],
    tags=[TAG_DEVICES],
    operation_id="get_sensor_slot",
    parameters=[OpenApiParameter("slot_id", int, OpenApiParameter.PATH)],
    responses={200: SensorSlotOutSerializer, **error_responses(401, 403, 404)},
)
@extend_schema(
    methods=["PATCH"],
    tags=[TAG_DEVICES],
    operation_id="update_sensor_slot",
    parameters=[OpenApiParameter("slot_id", int, OpenApiParameter.PATH)],
    request=SensorSlotUpdateSerializer,
    responses={200: SensorSlotOutSerializer, 409: CONFLICT_RESPONSE, **error_responses(400, 401, 403, 404)},
)
@extend_schema(
    methods=["DELETE"],
    tags=[TAG_DEVICES],
    operation_id="delete_sensor_slot",
    parameters=[OpenApiParameter("slot_id", int, OpenApiParameter.PATH)],
    responses={204: None, 409: CONFLICT_RESPONSE, **error_responses(401, 403, 404)},
)
@api_view(["GET", "PATCH", "DELETE"])
@permission_classes([IsAuthenticated])
def slot_detail(request, slot_id: int):
    org_id, roles, claims = _org_and_roles(request)
    if not org_id:
        return Response({"error": "no active org"}, status=403)
    slot = SensorSlot.objects.select_related("group", "active_unit").filter(org_id=org_id, pk=slot_id).first()
    if slot is None:
        return Response({"error": "slot not found"}, status=404)
    if not _has_staff_session(request, claims) and not can_access_slot(
        request.user,
        org_id,
        slot.pk,
    ):
        return Response({"error": "slot not found"}, status=404)

    if request.method == "GET":
        return Response(_slot_out(slot))

    if request.method == "DELETE":
        if "owner" not in roles or (
            not _has_staff_session(request, claims)
            and not can_access_slot(request.user, org_id, slot.pk, min_role="owner")
        ):
            return Response({"error": "only org owner may delete slots"}, status=403)
        if slot.active_unit_id is not None or SensorHardwareHistory.objects.filter(slot=slot).exists():
            return Response({"error": "slot has hardware history or active unit"}, status=409)
        from apps.telemetry.models import SensorTelemetry

        if SensorTelemetry.objects.filter(org_id=org_id, slot_id=slot.pk).exists():
            return Response({"error": "slot already has telemetry history"}, status=409)
        with transaction.atomic():
            AccountActivityLog.objects.create(
                actor=request.user,
                org_id=org_id,
                slot=None,
                action="SENSOR_SLOT_DELETED",
                ip_address=request.META.get("REMOTE_ADDR"),
                details={"slot_id": slot.id, "name": slot.name},
            )
            slot.delete()
        return Response(status=204)

    if (not ({"owner", "operator"} & roles) and not _has_staff_session(request, claims)) or (
        not _has_staff_session(request, claims)
        and not can_access_slot(request.user, org_id, slot.pk, min_role="operator")
    ):
        return Response({"error": "forbidden"}, status=403)

    serializer = SensorSlotUpdateSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid update", "detail": serializer.errors}, status=400)
    data = serializer.validated_data
    update_fields = []
    if "name" in data:
        new_name = data["name"].strip()
        if SensorSlot.objects.filter(org_id=org_id, name=new_name).exclude(pk=slot.pk).exists():
            return Response({"error": "slot name already exists"}, status=409)
        slot.name = new_name
        update_fields.append("name")
    if "group_id" in data:
        gid = data["group_id"]
        if gid is None:
            slot.group = None
        else:
            grp = SensorGroup.objects.filter(org_id=org_id, pk=gid).first()
            if grp is None:
                return Response({"error": "group not found in org"}, status=400)
            slot.group = grp
        update_fields.append("group")
    if "code" in data:
        slot.code = (data["code"] or "").strip() or None
        update_fields.append("code")
    if "location_note" in data:
        slot.location_note = (data["location_note"] or "").strip() or None
        update_fields.append("location_note")
    if "report_interval_sec" in data:
        slot.report_interval_sec = data["report_interval_sec"]
        update_fields.append("report_interval_sec")

    if update_fields:
        with transaction.atomic():
            slot.save(update_fields=update_fields)
            if "report_interval_sec" in update_fields and slot.active_unit_id:
                unit = DeviceUnit.objects.select_for_update().get(unit_id=slot.active_unit_id)
                unit.desired_config_version += 1
                unit.save(update_fields=["desired_config_version"])
                slot.active_unit = unit
        if "report_interval_sec" in update_fields and slot.active_unit_id:
            from apps.provisioning.services import publish_desired_config_for_slot

            publish_desired_config_for_slot(slot)

    slot = SensorSlot.objects.select_related("group", "active_unit").get(pk=slot.pk)
    return Response(_slot_out(slot))


@extend_schema(
    methods=["GET"],
    tags=[TAG_DEVICES],
    operation_id="get_slot_roc_config",
    parameters=[OpenApiParameter("slot_id", int, OpenApiParameter.PATH)],
    responses={200: RocConfigResponseSerializer, **error_responses(401, 403, 404)},
)
@extend_schema(
    methods=["PUT"],
    tags=[TAG_DEVICES],
    operation_id="update_slot_roc_config",
    parameters=[OpenApiParameter("slot_id", int, OpenApiParameter.PATH)],
    request=RocConfigUpdateSerializer,
    responses={200: RocConfigResponseSerializer, **error_responses(400, 401, 403, 404)},
)
@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def slot_roc_config(request, slot_id: int):
    org_id, roles, claims = _org_and_roles(request)
    if not org_id:
        return Response({"error": "no active org"}, status=403)
    slot = SensorSlot.objects.select_related("active_unit").filter(org_id=org_id, pk=slot_id).first()
    if slot is None:
        return Response({"error": "slot not found"}, status=404)
    if not _has_staff_session(request, claims) and not can_access_slot(
        request.user,
        org_id,
        slot.pk,
    ):
        return Response({"error": "slot not found"}, status=404)

    if request.method == "GET":
        unit = slot.active_unit
        return Response(
            {
                "slot_id": slot.id,
                "roc_config": effective_roc_config(slot.roc_config),
                "config_version": unit.desired_config_version if unit else None,
                "published": False,
            }
        )

    if not ({"owner", "operator"} & roles) or (
        not _has_staff_session(request, claims)
        and not can_access_slot(request.user, org_id, slot.pk, min_role="operator")
    ):
        return Response({"error": "owner or operator role required"}, status=403)

    serializer = RocConfigUpdateSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid roc config", "detail": serializer.errors}, status=400)

    merged = effective_roc_config(slot.roc_config)
    data = serializer.validated_data
    if "enabled" in data:
        merged["enabled"] = data["enabled"]
    if "thresholds" in data:
        for k, v in data["thresholds"].items():
            merged["thresholds"][k] = round(float(v), 4)
    for key in ("exit_ratio", "settling_hold_sec", "max_live_duration_sec", "lockout_cooldown_sec"):
        if key in data:
            merged[key] = data[key]

    published = False
    new_ver = None
    with transaction.atomic():
        slot.roc_config = merged
        slot.save(update_fields=["roc_config"])
        if slot.active_unit_id:
            unit = DeviceUnit.objects.select_for_update().get(unit_id=slot.active_unit_id)
            unit.desired_config_version += 1
            unit.save(update_fields=["desired_config_version"])
            slot.active_unit = unit
            new_ver = unit.desired_config_version
        AccountActivityLog.objects.create(
            actor=request.user,
            org_id=org_id,
            slot=slot,
            action="SLOT_ROC_CONFIG_UPDATED",
            ip_address=request.META.get("REMOTE_ADDR"),
            details={"roc_config": merged},
        )
    if slot.active_unit_id:
        from apps.provisioning.services import publish_desired_config_for_slot

        published = publish_desired_config_for_slot(slot)

    return Response(
        {
            "slot_id": slot.id,
            "roc_config": merged,
            "config_version": new_ver,
            "published": published,
        }
    )


@extend_schema(
    tags=[TAG_DEVICES],
    operation_id="get_slot_hardware_history",
    parameters=[OpenApiParameter("slot_id", int, OpenApiParameter.PATH)],
    responses={200: HardwareHistoryOutSerializer(many=True), **error_responses(401, 403, 404)},
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def slot_hardware_history(request, slot_id: int):
    org_id, roles, claims = _org_and_roles(request)
    if not org_id:
        return Response({"error": "no active org"}, status=403)
    slot = SensorSlot.objects.filter(org_id=org_id, pk=slot_id).first()
    if slot is None:
        return Response({"error": "slot not found"}, status=404)
    if not _has_staff_session(request, claims) and not can_access_slot(
        request.user,
        org_id,
        slot.pk,
        min_role="operator" if request.method != "GET" else None,
    ):
        return Response({"error": "slot not found"}, status=404)

    rows = SensorHardwareHistory.objects.filter(org_id=org_id, slot=slot).order_by("-installed_at")
    return Response(
        [
            {
                "id": r.id,
                "slot_id": r.slot_id,
                "unit_id": r.unit_id,
                "hardware_id": r.hardware_id,
                "installed_at": r.installed_at.isoformat() if r.installed_at else None,
                "removed_at": r.removed_at.isoformat() if r.removed_at else None,
                "replace_reason": r.replace_reason,
            }
            for r in rows
        ]
    )


@extend_schema(
    tags=[TAG_DEVICES],
    operation_id="replace_slot_unit",
    summary="Atomically hot-swap physical DeviceUnit on a permanent SensorSlot",
    parameters=[OpenApiParameter("slot_id", int, OpenApiParameter.PATH)],
    request=ReplaceUnitRequestSerializer,
    responses={
        200: ReplaceUnitResponseSerializer,
        409: CONFLICT_RESPONSE,
        **error_responses(400, 401, 403, 404),
    },
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def slot_replace_unit(request, slot_id: int):
    org_id, roles, claims = _org_and_roles(request)
    if not org_id:
        return Response({"error": "no active org"}, status=403)
    if "owner" not in roles and not _has_staff_session(request, claims):
        return Response({"error": "only owner or authorized installer/support may replace units"}, status=403)

    serializer = ReplaceUnitRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid replace payload", "detail": serializer.errors}, status=400)

    data = serializer.validated_data
    new_unit_id = data["new_unit_id"].strip()
    claim_code = (data.get("claim_code") or "").strip()
    reason = (data.get("replace_reason") or "hardware replacement").strip()
    now = timezone.now()

    with transaction.atomic():
        slot = SensorSlot.objects.select_for_update().filter(org_id=org_id, pk=slot_id).first()
        if slot is None:
            return Response({"error": "slot not found"}, status=404)
        if slot.provisioning_status in {"SUSPENDED", "DECOMMISSIONED"}:
            return Response(
                {"error": f"cannot replace unit on {slot.provisioning_status} slot"},
                status=409,
            )

        new_unit = DeviceUnit.objects.select_for_update().filter(unit_id=new_unit_id).first()
        if new_unit is None:
            return Response({"error": "new_unit_id not found"}, status=404)
        if new_unit.state != "REGISTERED":
            return Response({"error": f"new_unit_id is in state {new_unit.state}, expected REGISTERED"}, status=409)
        if not claim_code or not new_unit.claim_code_hash or not verify_password(
            claim_code, new_unit.claim_code_hash
        ):
            return Response({"error": "invalid claim_code"}, status=403)

        old_unit_id = slot.active_unit_id
        if old_unit_id:
            if old_unit_id == new_unit.unit_id:
                return Response({"error": "unit is already bound to this slot"}, status=409)
            old_unit = DeviceUnit.objects.select_for_update().get(unit_id=old_unit_id)
            old_unit.state = "RETIRED"
            old_unit.retired_at = now
            old_unit.save(update_fields=["state", "retired_at"])
            MqttDeviceCredential.objects.filter(device_id=old_unit_id).update(is_active=False)
            revoke_unit_acls(old_unit_id, keep_device_lane=False)
            from apps.mqtt_auth.services import kick_unit_client

            transaction.on_commit(lambda uid=old_unit_id: kick_unit_client(uid))
            SensorHardwareHistory.objects.filter(
                org_id=org_id, slot=slot, unit_id=old_unit_id, removed_at__isnull=True
            ).update(removed_at=now, removed_by=request.user, replace_reason=reason)

        new_unit.state = "BOUND"
        new_unit.claimed_at = now
        new_unit.bound_at = now
        new_unit.claim_code_hash = None
        new_unit.desired_config_version += 1
        new_unit.applied_config_version = 0
        new_unit.save(
            update_fields=[
                "state",
                "claimed_at",
                "bound_at",
                "claim_code_hash",
                "desired_config_version",
                "applied_config_version",
            ]
        )

        slot.active_unit = new_unit
        slot.provisioning_status = "PENDING_INSTALLATION"
        slot.save(update_fields=["active_unit", "provisioning_status"])

        SensorHardwareHistory.objects.create(
            org_id=org_id,
            slot=slot,
            unit=new_unit,
            hardware_id=new_unit.hardware_id,
            installed_at=now,
            installed_by=request.user,
            replace_reason=reason,
        )
        sync_unit_acls(new_unit.unit_id, org_id=org_id)

        AccountActivityLog.objects.create(
            actor=request.user,
            org_id=org_id,
            group_id=slot.group_id,
            slot=slot,
            action="UNIT_REPLACED",
            ip_address=request.META.get("REMOTE_ADDR"),
            details={
                "old_unit_id": old_unit_id,
                "new_unit_id": new_unit.unit_id,
                "reason": reason,
            },
        )
        PlatformAuditLog.objects.create(
            actor=request.user,
            action="UNIT_REPLACED",
            target_type="sensor_slot",
            target_id=str(slot.id),
            ip_address=request.META.get("REMOTE_ADDR"),
            details={"old_unit_id": old_unit_id, "new_unit_id": new_unit.unit_id},
        )

    if old_unit_id:
        invalidate_slot_caches(slot_id=slot.id, org_id=org_id, unit_id=old_unit_id)
        clear_unit_status(old_unit_id)
    invalidate_slot_caches(slot_id=slot.id, org_id=org_id, unit_id=new_unit.unit_id)

    from apps.provisioning.services import publish_desired_config_for_slot

    published = publish_desired_config_for_slot(slot)
    return Response(
        {
            "slot_id": slot.id,
            "old_unit_id": old_unit_id,
            "new_unit_id": new_unit.unit_id,
            "provisioning_status": slot.provisioning_status,
            "published": published,
        }
    )


# ---------------------------------------------------------------------------
# DevicePhotos
# ---------------------------------------------------------------------------


@extend_schema(
    methods=["GET"],
    tags=[TAG_DEVICES],
    operation_id="list_slot_photos",
    parameters=[OpenApiParameter("slot_id", int, OpenApiParameter.PATH)],
    responses={200: DevicePhotoOutSerializer(many=True), **error_responses(401, 403, 404)},
)
@extend_schema(
    methods=["POST"],
    tags=[TAG_DEVICES],
    operation_id="upload_slot_photo",
    parameters=[OpenApiParameter("slot_id", int, OpenApiParameter.PATH)],
    request=DevicePhotoCreateSerializer,
    responses={201: DevicePhotoOutSerializer, **error_responses(400, 401, 403, 404)},
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser, JSONParser])
def slot_photos(request, slot_id: int):
    org_id, roles, claims = _org_and_roles(request)
    if not org_id:
        return Response({"error": "no active org"}, status=403)
    slot = SensorSlot.objects.filter(org_id=org_id, pk=slot_id).first()
    if slot is None:
        return Response({"error": "slot not found"}, status=404)
    if not _has_staff_session(request, claims) and not can_access_slot(
        request.user,
        org_id,
        slot.pk,
    ):
        return Response({"error": "slot not found"}, status=404)

    if request.method == "GET":
        photos = DevicePhoto.objects.filter(org_id=org_id, slot=slot).order_by("-is_primary", "-uploaded_at")
        return Response(
            [
                {
                    "id": p.id,
                    "slot_id": p.slot_id,
                    "file_url": p.file_url,
                    "description": p.description,
                    "is_primary": p.is_primary,
                    "uploaded_at": p.uploaded_at.isoformat() if p.uploaded_at else None,
                }
                for p in photos
            ]
        )

    if (not ({"owner", "operator"} & roles) and not _has_staff_session(request, claims)) or (
        not _has_staff_session(request, claims)
        and not can_access_slot(request.user, org_id, slot.pk, min_role="operator")
    ):
        return Response({"error": "forbidden"}, status=403)

    upload = request.FILES.get("file")
    file_url = (request.data.get("file_url") or "").strip()
    if upload is not None:
        ext = os.path.splitext(upload.name or "")[1].lower()
        if ext not in _ALLOWED_PHOTO_EXTS:
            return Response({"error": "unsupported image type"}, status=400)
        if getattr(upload, "size", 0) > _MAX_PHOTO_BYTES:
            return Response({"error": "image exceeds 5MB limit"}, status=400)
        rel_path = f"slots/{org_id}/{slot.id}/{uuid4().hex}{ext}"
        saved = default_storage.save(rel_path, upload)
        file_url = str(getattr(settings, "MEDIA_URL", "/media/")).rstrip("/") + "/" + saved.lstrip("/")
    else:
        if file_url and (
            len(file_url) > 500 or not file_url.startswith(("https://", "http://", "/media/"))
        ):
            return Response({"error": "invalid file_url"}, status=400)
    if not file_url:
        return Response({"error": "file or file_url is required"}, status=400)

    is_primary = str(request.data.get("is_primary", "")).lower() in {"1", "true", "yes"}
    description = (request.data.get("description") or "").strip() or None

    with transaction.atomic():
        if is_primary:
            DevicePhoto.objects.filter(org_id=org_id, slot=slot, is_primary=True).update(
                is_primary=False
            )
        photo = DevicePhoto.objects.create(
            org_id=org_id,
            slot=slot,
            uploaded_by=request.user,
            file_url=file_url,
            description=description,
            is_primary=is_primary,
        )
    return Response(
        {
            "id": photo.id,
            "slot_id": photo.slot_id,
            "file_url": photo.file_url,
            "description": photo.description,
            "is_primary": photo.is_primary,
            "uploaded_at": photo.uploaded_at.isoformat() if photo.uploaded_at else None,
        },
        status=201,
    )


@extend_schema(
    tags=[TAG_DEVICES],
    operation_id="delete_slot_photo",
    parameters=[
        OpenApiParameter("slot_id", int, OpenApiParameter.PATH),
        OpenApiParameter("photo_id", int, OpenApiParameter.PATH),
    ],
    responses={204: None, **error_responses(401, 403, 404)},
)
@api_view(["DELETE"])
@permission_classes([IsAuthenticated])
def slot_photo_delete(request, slot_id: int, photo_id: int):
    org_id, roles, claims = _org_and_roles(request)
    if not org_id:
        return Response({"error": "no active org"}, status=403)
    if not ({"owner", "operator"} & roles) and not _has_staff_session(request, claims):
        return Response({"error": "forbidden"}, status=403)
    if not _has_staff_session(request, claims) and not can_access_slot(
        request.user, org_id, slot_id, min_role="operator"
    ):
        return Response({"error": "slot not found"}, status=404)
    photo = DevicePhoto.objects.filter(org_id=org_id, slot_id=slot_id, pk=photo_id).first()
    if photo is None:
        return Response({"error": "photo not found"}, status=404)
    photo.delete()
    return Response(status=204)
