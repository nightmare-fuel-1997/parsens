"""REST endpoints for installation requests, installer jobs, desired config & device commands."""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.db import transaction
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.accounts.permissions import _claims, can_access_slot
from apps.accounts.platform_gate import (
    INSTALLER_STAFF_ROLES,
    PLATFORM_ORG_READ_ROLES,
    staff_denied,
)
from apps.auditing.models import AccountActivityLog
from apps.common.schemas import CONFLICT_RESPONSE, TAG_PLATFORM, TAG_PROVISIONING, error_responses
from apps.devices.models import SensorSlot
from apps.mqtt_auth.models import MqttDeviceCredential
from apps.mqtt_auth.publisher import PacketTooLargeError
from apps.mqtt_auth.services import unit_config_payload
from apps.provisioning.installations import (
    approve_installation_request,
    bind_unit_to_slot,
    open_installer_session,
    reject_installation_request,
    submit_installation_job,
)
from apps.provisioning.models import DeviceCommand, InstallationJob, InstallationRequest
from apps.provisioning.serializers import (
    DeviceCommandIssueSerializer,
    DeviceCommandOutSerializer,
    InstallationJobOutSerializer,
    InstallationRequestCreateSerializer,
    InstallationRequestOutSerializer,
    InstallationReviewSerializer,
    InstallerBindRequestSerializer,
    InstallerBindResponseSerializer,
    InstallerSessionResponseSerializer,
    InstallerSubmitRequestSerializer,
)
from apps.provisioning.services import (
    ProvisioningConflictError,
    issue_command,
    publish_desired_config_for_slot,
    resume_slot,
    suspend_slot,
)
from apps.tenants.context import admin_alias, tenant_context

User = get_user_model()


def _req_out(req_obj: InstallationRequest) -> dict:
    return {
        "id": req_obj.id,
        "org_id": str(req_obj.org_id),
        "requested_by_id": req_obj.requested_by_id,
        "requested_slot_count": req_obj.requested_slot_count,
        "notes": req_obj.notes,
        "status": req_obj.status,
        "rejection_reason": req_obj.rejection_reason,
        "reviewed_at": req_obj.reviewed_at.isoformat() if req_obj.reviewed_at else None,
        "created_at": req_obj.created_at.isoformat() if req_obj.created_at else None,
    }


def _job_out(job: InstallationJob) -> dict:
    return {
        "id": job.id,
        "org_id": str(job.org_id),
        "request_id": job.request_id,
        "assigned_installer_id": job.assigned_installer_id,
        "status": job.status,
        "slots_bound_count": job.slots_bound_count,
        "notes": job.notes,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
    }


def _cmd_out(cmd: DeviceCommand) -> dict:
    return {
        "command_id": str(cmd.command_id),
        "slot_id": cmd.slot_id,
        "unit_id": cmd.unit_id,
        "action": cmd.action,
        "params": cmd.params,
        "status": cmd.status,
        "result": cmd.result,
        "error_detail": cmd.error_detail,
        "created_at": cmd.created_at.isoformat() if cmd.created_at else None,
        "ack_at": cmd.ack_at.isoformat() if cmd.ack_at else None,
        "completed_at": cmd.completed_at.isoformat() if cmd.completed_at else None,
        "expires_at": cmd.expires_at.isoformat() if cmd.expires_at else None,
    }


# ---------------------------------------------------------------------------
# Installation Requests & Platform Review
# ---------------------------------------------------------------------------


@extend_schema(
    methods=["GET"],
    tags=[TAG_PROVISIONING],
    operation_id="list_installation_requests",
    responses={200: InstallationRequestOutSerializer(many=True), **error_responses(401, 403)},
)
@extend_schema(
    methods=["POST"],
    tags=[TAG_PROVISIONING],
    operation_id="create_installation_request",
    request=InstallationRequestCreateSerializer,
    responses={201: InstallationRequestOutSerializer, **error_responses(400, 401, 403)},
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def installation_requests(request):
    claims = _claims(request)
    org_id = claims.get("org_id")
    roles = set(claims.get("roles", []))

    if request.method == "GET":
        status_param = (request.query_params.get("status") or "").strip().upper()
        if status_param == "PENDING_REVIEW":
            status_param = "PENDING"
        if request.user.is_platform_staff and not org_id:
            denied = staff_denied(request, PLATFORM_ORG_READ_ROLES | INSTALLER_STAFF_ROLES)
            if denied is not None:
                return denied
            qs = InstallationRequest.objects.using(admin_alias()).order_by("-created_at")
            if status_param:
                qs = qs.filter(status=status_param)
            rows = qs[:200]
            return Response([_req_out(r) for r in rows])
        if not org_id:
            return Response({"error": "no active org"}, status=403)
        qs = InstallationRequest.objects.filter(org_id=org_id).order_by("-created_at")
        if status_param:
            qs = qs.filter(status=status_param)
        return Response([_req_out(r) for r in qs])

    if not org_id or "owner" not in roles:
        return Response({"error": "only org owner may request installation"}, status=403)

    serializer = InstallationRequestCreateSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid request payload", "detail": serializer.errors}, status=400)
    data = serializer.validated_data

    with transaction.atomic():
        req_obj = InstallationRequest.objects.create(
            org_id=org_id,
            requested_by=request.user,
            requested_slot_count=data["requested_slot_count"],
            notes=data.get("notes") or None,
        )
        AccountActivityLog.objects.create(
            actor=request.user,
            org_id=org_id,
            action="INSTALLATION_REQUEST_CREATED",
            details={"request_id": req_obj.id, "slot_count": req_obj.requested_slot_count},
        )
    return Response(_req_out(req_obj), status=201)


@extend_schema(
    tags=[TAG_PLATFORM],
    operation_id="review_installation_request",
    parameters=[OpenApiParameter("request_id", int, OpenApiParameter.PATH)],
    request=InstallationReviewSerializer,
    responses={
        200: InstallationRequestOutSerializer,
        409: CONFLICT_RESPONSE,
        **error_responses(400, 401, 403, 404),
    },
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def review_installation_request(request, request_id: int):
    denied = staff_denied(request, PLATFORM_ORG_READ_ROLES)
    if denied is not None:
        return denied
    req_obj = InstallationRequest.objects.using(admin_alias()).filter(pk=request_id).first()
    if req_obj is None:
        return Response({"error": "installation request not found"}, status=404)

    serializer = InstallationReviewSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid review payload", "detail": serializer.errors}, status=400)
    data = serializer.validated_data

    try:
        if data["decision"] == "approve":
            installer_id = data.get("installer_id")
            if not installer_id:
                return Response({"error": "installer_id is required on approval"}, status=400)
            installer = User.objects.filter(pk=installer_id, is_active=True).first()
            if installer is None:
                return Response({"error": "installer user not found"}, status=400)
            job = approve_installation_request(
                req_obj,
                reviewer=request.user,
                installer_user=installer,
                notes=data.get("notes", ""),
            )
            req_obj.refresh_from_db(using=admin_alias())
            return Response({"request": _req_out(req_obj), "job": _job_out(job)})
        else:
            reason = (data.get("reason") or "").strip()
            if not reason:
                return Response({"error": "reason is required when rejecting"}, status=400)
            updated = reject_installation_request(req_obj, reviewer=request.user, reason=reason)
            return Response(_req_out(updated))
    except ProvisioningConflictError as exc:
        return Response({"error": str(exc)}, status=409)


# ---------------------------------------------------------------------------
# Installer Jobs, Sessions & Claiming Binding
# ---------------------------------------------------------------------------


@extend_schema(
    tags=[TAG_PLATFORM],
    operation_id="list_installation_jobs",
    responses={200: InstallationJobOutSerializer(many=True), **error_responses(401, 403)},
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def installation_jobs_list(request):
    denied = staff_denied(request, INSTALLER_STAFF_ROLES | PLATFORM_ORG_READ_ROLES)
    if denied is not None:
        return denied
    qs = InstallationJob.objects.using(admin_alias()).order_by("-created_at")
    if request.user.staff_role == "installer" and not request.user.is_superuser:
        qs = qs.filter(assigned_installer=request.user)
    return Response([_job_out(j) for j in qs[:200]])


@extend_schema(
    tags=[TAG_PLATFORM],
    operation_id="open_installer_session",
    parameters=[OpenApiParameter("job_id", int, OpenApiParameter.PATH)],
    responses={
        200: InstallerSessionResponseSerializer,
        409: CONFLICT_RESPONSE,
        **error_responses(401, 403, 404),
    },
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def installer_job_session(request, job_id: int):
    denied = staff_denied(request, INSTALLER_STAFF_ROLES)
    if denied is not None:
        return denied
    job = InstallationJob.objects.using(admin_alias()).filter(pk=job_id).first()
    if job is None:
        return Response({"error": "installation job not found"}, status=404)
    if (
        not request.user.is_superuser
        and request.user.staff_role != "admin"
        and job.assigned_installer_id != request.user.id
    ):
        return Response({"error": "job is assigned to another installer"}, status=403)
    try:
        payload = open_installer_session(
            job, installer_user=request.user, ip_address=request.META.get("REMOTE_ADDR")
        )
    except ProvisioningConflictError as exc:
        return Response({"error": str(exc)}, status=409)
    return Response(payload)


def _verify_installer_session(request, job_id: int) -> tuple[InstallationJob | None, Response | None]:
    claims = _claims(request)
    if not claims.get("installer_session") or not claims.get("org_id"):
        return None, Response({"error": "active installer_session token required"}, status=403)
    if claims.get("job_id") not in (None, job_id):
        return None, Response({"error": "installer session is scoped to another job"}, status=403)
    job = InstallationJob.objects.filter(pk=job_id, org_id=claims["org_id"]).first()
    if job is None:
        return None, Response({"error": "installation job not found"}, status=404)
    return job, None


@extend_schema(
    tags=[TAG_PLATFORM],
    operation_id="bind_unit_in_installer_job",
    parameters=[OpenApiParameter("job_id", int, OpenApiParameter.PATH)],
    request=InstallerBindRequestSerializer,
    responses={
        200: InstallerBindResponseSerializer,
        409: CONFLICT_RESPONSE,
        **error_responses(400, 401, 403, 404),
    },
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def installer_job_bind(request, job_id: int):
    job, err = _verify_installer_session(request, job_id)
    if err is not None:
        return err

    serializer = InstallerBindRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid bind payload", "detail": serializer.errors}, status=400)
    data = serializer.validated_data

    try:
        slot, published = bind_unit_to_slot(
            job,
            installer_user=request.user,
            unit_id=data["unit_id"],
            claim_code=data["claim_code"],
            slot_id=data.get("slot_id"),
            slot_name=data.get("slot_name"),
            group_id=data.get("group_id"),
            location_note=data.get("location_note"),
        )
    except LookupError as exc:
        return Response({"error": str(exc)}, status=404)
    except PermissionError as exc:
        return Response({"error": str(exc)}, status=403)
    except ProvisioningConflictError as exc:
        return Response({"error": str(exc)}, status=409)
    except ValueError as exc:
        return Response({"error": str(exc)}, status=400)

    return Response(
        {
            "slot_id": slot.id,
            "unit_id": slot.active_unit_id,
            "provisioning_status": slot.provisioning_status,
            "desired_config_published": published,
        }
    )


@extend_schema(
    tags=[TAG_PLATFORM],
    operation_id="submit_installer_job",
    parameters=[OpenApiParameter("job_id", int, OpenApiParameter.PATH)],
    request=InstallerSubmitRequestSerializer,
    responses={
        200: InstallationJobOutSerializer,
        409: CONFLICT_RESPONSE,
        **error_responses(401, 403, 404),
    },
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def installer_job_submit(request, job_id: int):
    job, err = _verify_installer_session(request, job_id)
    if err is not None:
        return err
    try:
        updated = submit_installation_job(
            job,
            installer_user=request.user,
            notes=str(request.data.get("notes") or ""),
        )
    except ProvisioningConflictError as exc:
        return Response({"error": str(exc)}, status=409)
    return Response(_job_out(updated))


# ---------------------------------------------------------------------------
# Slot Commands (DIAG, REBOOT, REFRESH_CFG), Desired Config & Suspend/Resume
# ---------------------------------------------------------------------------


def _slot_for_member(request, slot_id: int):
    claims = _claims(request)
    org_id = claims.get("org_id")
    roles = set(claims.get("roles", []))
    if not org_id:
        return None, roles, Response({"error": "no active org"}, status=403)
    slot = SensorSlot.objects.select_related("active_unit").filter(org_id=org_id, pk=slot_id).first()
    req_min_role = "operator" if request.method != "GET" else None
    if slot is None or not can_access_slot(request.user, org_id, slot_id, min_role=req_min_role):
        return None, roles, Response({"error": "slot not found"}, status=404)
    return slot, roles, None


@extend_schema(
    methods=["GET"],
    tags=[TAG_PROVISIONING],
    operation_id="list_slot_commands",
    parameters=[OpenApiParameter("slot_id", int, OpenApiParameter.PATH)],
    responses={200: DeviceCommandOutSerializer(many=True), **error_responses(401, 403, 404)},
)
@extend_schema(
    methods=["POST"],
    tags=[TAG_PROVISIONING],
    operation_id="issue_slot_command",
    parameters=[OpenApiParameter("slot_id", int, OpenApiParameter.PATH)],
    request=DeviceCommandIssueSerializer,
    responses={
        201: DeviceCommandOutSerializer,
        409: CONFLICT_RESPONSE,
        **error_responses(400, 401, 403, 404),
    },
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def slot_commands(request, slot_id: int):
    slot, roles, denied = _slot_for_member(request, slot_id)
    if denied is not None:
        return denied

    if request.method == "GET":
        rows = DeviceCommand.objects.filter(org_id=slot.org_id, slot=slot).order_by("-created_at")[:100]
        return Response([_cmd_out(c) for c in rows])

    if not ({"owner", "operator"} & roles):
        return Response({"error": "owner or operator role required"}, status=403)

    serializer = DeviceCommandIssueSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid command payload", "detail": serializer.errors}, status=400)
    data = serializer.validated_data
    try:
        cmd, published = issue_command(
            slot,
            action=data["action"],
            params=data.get("params") or {},
            actor=request.user,
            ttl_sec=data.get("ttl_sec"),
        )
    except ProvisioningConflictError as exc:
        return Response({"error": str(exc)}, status=409)
    except PacketTooLargeError as exc:
        return Response({"error": str(exc)}, status=400)
    out = _cmd_out(cmd)
    out["published"] = published
    return Response(out, status=201)


@extend_schema(
    methods=["GET"],
    tags=[TAG_PROVISIONING],
    operation_id="get_slot_diagnostics",
    parameters=[OpenApiParameter("slot_id", int, OpenApiParameter.PATH)],
    responses={200: dict, **error_responses(401, 403, 404)},
)
@extend_schema(
    methods=["POST"],
    tags=[TAG_PROVISIONING],
    operation_id="trigger_slot_diagnostics",
    parameters=[OpenApiParameter("slot_id", int, OpenApiParameter.PATH)],
    responses={202: DeviceCommandOutSerializer, 409: CONFLICT_RESPONSE, **error_responses(401, 403, 404)},
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def slot_diagnostics(request, slot_id: int):
    slot, roles, denied = _slot_for_member(request, slot_id)
    if denied is not None:
        return denied

    if request.method == "GET":
        unit = slot.active_unit
        return Response(
            {
                "slot_id": slot.id,
                "unit_id": unit.unit_id if unit else None,
                "fw_version": unit.fw_version if unit else None,
                "last_diag": unit.last_diag if unit else None,
                "last_diag_at": unit.last_diag_at.isoformat() if (unit and unit.last_diag_at) else None,
            }
        )

    if not ({"owner", "operator"} & roles):
        return Response({"error": "owner or operator role required"}, status=403)
    try:
        cmd, published = issue_command(slot, action="DIAG", params={}, actor=request.user)
    except ProvisioningConflictError as exc:
        return Response({"error": str(exc)}, status=409)
    out = _cmd_out(cmd)
    out["published"] = published
    return Response(out, status=202)


@extend_schema(
    tags=[TAG_PROVISIONING],
    operation_id="reboot_slot_device",
    parameters=[OpenApiParameter("slot_id", int, OpenApiParameter.PATH)],
    responses={202: DeviceCommandOutSerializer, 409: CONFLICT_RESPONSE, **error_responses(401, 403, 404)},
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def slot_reboot(request, slot_id: int):
    slot, roles, denied = _slot_for_member(request, slot_id)
    if denied is not None:
        return denied
    if not ({"owner", "operator"} & roles):
        return Response({"error": "owner or operator role required"}, status=403)
    try:
        cmd, published = issue_command(slot, action="REBOOT", params={}, actor=request.user)
    except ProvisioningConflictError as exc:
        return Response({"error": str(exc)}, status=409)
    out = _cmd_out(cmd)
    out["published"] = published
    return Response(out, status=202)


@extend_schema(
    methods=["GET"],
    tags=[TAG_PROVISIONING],
    operation_id="get_slot_desired_config",
    parameters=[OpenApiParameter("slot_id", int, OpenApiParameter.PATH)],
    responses={200: dict, **error_responses(401, 403, 404)},
)
@extend_schema(
    methods=["POST"],
    tags=[TAG_PROVISIONING],
    operation_id="push_slot_desired_config",
    parameters=[OpenApiParameter("slot_id", int, OpenApiParameter.PATH)],
    responses={200: dict, **error_responses(401, 403, 404)},
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def slot_desired_config(request, slot_id: int):
    slot, roles, denied = _slot_for_member(request, slot_id)
    if denied is not None:
        return denied
    if not slot.active_unit_id:
        return Response({"error": "no active unit bound to slot"}, status=404)
    unit = slot.active_unit

    if request.method == "GET":
        cred = MqttDeviceCredential.objects.filter(device_id=unit.unit_id).first()
        return Response(unit_config_payload(unit, slot, cred))

    if not ({"owner", "operator"} & roles):
        return Response({"error": "owner or operator role required"}, status=403)
    published = publish_desired_config_for_slot(slot)
    return Response(
        {
            "slot_id": slot.id,
            "unit_id": unit.unit_id,
            "desired_config_version": unit.desired_config_version,
            "published": published,
        }
    )


@extend_schema(
    tags=[TAG_PROVISIONING],
    operation_id="suspend_slot",
    parameters=[OpenApiParameter("slot_id", int, OpenApiParameter.PATH)],
    responses={200: dict, 409: CONFLICT_RESPONSE, **error_responses(401, 403, 404)},
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def slot_suspend(request, slot_id: int):
    slot, roles, denied = _slot_for_member(request, slot_id)
    if denied is not None:
        return denied
    if "owner" not in roles:
        return Response({"error": "only org owner may suspend slots"}, status=403)
    try:
        updated = suspend_slot(slot, actor=request.user, reason=str(request.data.get("reason") or ""))
    except ProvisioningConflictError as exc:
        return Response({"error": str(exc)}, status=409)
    return Response({"slot_id": updated.id, "provisioning_status": updated.provisioning_status})


@extend_schema(
    tags=[TAG_PROVISIONING],
    operation_id="resume_slot",
    parameters=[OpenApiParameter("slot_id", int, OpenApiParameter.PATH)],
    responses={200: dict, 409: CONFLICT_RESPONSE, **error_responses(401, 403, 404)},
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def slot_resume(request, slot_id: int):
    slot, roles, denied = _slot_for_member(request, slot_id)
    if denied is not None:
        return denied
    if "owner" not in roles:
        return Response({"error": "only org owner may resume slots"}, status=403)
    try:
        updated = resume_slot(slot, actor=request.user, reason=str(request.data.get("reason") or ""))
    except ProvisioningConflictError as exc:
        return Response({"error": str(exc)}, status=409)
    return Response({"slot_id": updated.id, "provisioning_status": updated.provisioning_status})
