"""Tenant ops endpoints: audit logs, reconciliation, password change & user sessions."""

from __future__ import annotations

from datetime import date

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.accounts.models import UserSession
from apps.accounts.permissions import _claims, allowed_slot_ids
from apps.auditing.models import AccountActivityLog, PlatformAuditLog
from apps.common.jalali import format_jalali_datetime
from apps.common.schemas import TAG_AUTH, TAG_OPS, TAG_PLATFORM, error_responses
from apps.tenants.context import admin_alias
from apps.monitoring.ops_serializers import (
    AuditLogOutSerializer,
    PasswordChangeRequestSerializer,
    ReconciliationOutSerializer,
    UserSessionOutSerializer,
)
from apps.monitoring.ops_services import daily_reconciliation
from apps.monitoring.ops_throttles import UserRateThrottle3PerMinute


@extend_schema(
    tags=[TAG_OPS],
    operation_id="list_audit_logs",
    parameters=[OpenApiParameter("slot_id", int, OpenApiParameter.QUERY, required=False)],
    responses={200: AuditLogOutSerializer(many=True), **error_responses(401, 403)},
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def audit_logs(request):
    claims = _claims(request)
    org_id = claims.get("org_id")
    roles = set(claims.get("roles", []))
    if not org_id:
        return Response({"error": "no active org"}, status=403)
    if not ({"owner", "operator"} & roles) and not claims.get("support_session"):
        return Response({"error": "owner or operator role required"}, status=403)

    qs = AccountActivityLog.objects.select_related("actor").filter(org_id=org_id).order_by("-timestamp")
    if "owner" not in roles and not claims.get("support_session"):
        allowed = allowed_slot_ids(request.user, org_id)
        if allowed is not None:
            qs = qs.filter(slot_id__in=allowed)
    slot_id_raw = request.query_params.get("slot_id")
    if slot_id_raw:
        try:
            slot_id_int = int(slot_id_raw)
        except (TypeError, ValueError):
            return Response({"error": "slot_id must be an integer"}, status=400)
        qs = qs.filter(slot_id=slot_id_int)

    return Response(
        [
            {
                "id": str(row.id),
                "timestamp": row.timestamp.isoformat(),
                "jalali_timestamp": format_jalali_datetime(row.timestamp),
                "actor_id": row.actor_id,
                "actor_username": row.actor.username if row.actor else None,
                "action": row.action,
                "ip_address": row.ip_address,
                "group_id": row.group_id,
                "slot_id": row.slot_id,
                "details": row.details,
            }
            for row in qs[:500]
        ]
    )


@extend_schema(
    tags=[TAG_OPS],
    operation_id="daily_reconciliation",
    parameters=[OpenApiParameter("day", str, OpenApiParameter.QUERY, required=False)],
    responses={200: ReconciliationOutSerializer, **error_responses(400, 401, 403)},
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def reconciliation(request):
    claims = _claims(request)
    org_id = claims.get("org_id")
    roles = set(claims.get("roles", []))
    if not org_id:
        return Response({"error": "no active org"}, status=403)
    if not ({"owner", "operator"} & roles) and not claims.get("support_session"):
        return Response({"error": "owner or operator role required"}, status=403)

    raw_day = request.query_params.get("day")
    target_day = None
    if raw_day:
        try:
            target_day = date.fromisoformat(raw_day.strip())
        except ValueError:
            return Response({"error": "day must be YYYY-MM-DD"}, status=400)

    allowed = (
        None
        if ("owner" in roles or claims.get("support_session"))
        else allowed_slot_ids(request.user, org_id)
    )
    return Response(daily_reconciliation(org_id, target_day=target_day, allowed_slots=allowed))


@extend_schema(
    tags=[TAG_AUTH],
    operation_id="change_password",
    request=PasswordChangeRequestSerializer,
    responses={200: dict, **error_responses(400, 401)},
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
@throttle_classes([UserRateThrottle3PerMinute])
def password_change(request):
    serializer = PasswordChangeRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid password payload", "detail": serializer.errors}, status=400)

    user = request.user
    old_pw = serializer.validated_data["old_password"]
    new_pw = serializer.validated_data["new_password"]
    if not user.check_password(old_pw):
        return Response({"error": "current password is incorrect"}, status=400)
    try:
        validate_password(new_pw, user=user)
    except DjangoValidationError as exc:
        return Response({"error": "weak password", "detail": list(exc.messages)}, status=400)

    current_sid = _claims(request).get("sid")
    with transaction.atomic():
        user.set_password(new_pw)
        user.save(update_fields=["password"])
        qs = UserSession.objects.filter(user=user, revoked_at__isnull=True)
        if current_sid:
            qs = qs.exclude(refresh_jti=current_sid)
        qs.update(revoked_at=timezone.now())
    return Response({"changed": True})


@extend_schema(
    tags=[TAG_AUTH],
    operation_id="list_user_sessions",
    responses={200: UserSessionOutSerializer(many=True), **error_responses(401)},
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def sessions(request):
    current_sid = _claims(request).get("sid")
    rows = UserSession.objects.filter(user=request.user).order_by("-last_seen_at")[:50]
    return Response(
        [
            {
                "id": s.id,
                "created_at": s.created_at.isoformat() if s.created_at else None,
                "last_seen_at": s.last_seen_at.isoformat() if s.last_seen_at else None,
                "ip": s.ip,
                "user_agent": s.user_agent,
                "current": bool(current_sid and s.refresh_jti == current_sid),
                "revoked_at": s.revoked_at.isoformat() if s.revoked_at else None,
            }
            for s in rows
        ]
    )


@extend_schema(
    tags=[TAG_AUTH],
    operation_id="revoke_user_session",
    parameters=[OpenApiParameter("session_id", int, OpenApiParameter.PATH)],
    responses={200: dict, **error_responses(401, 404)},
)
@api_view(["DELETE"])
@permission_classes([IsAuthenticated])
def session_revoke(request, session_id: int):
    session = UserSession.objects.filter(user=request.user, pk=session_id).first()
    if session is None:
        return Response({"error": "session not found"}, status=404)
    if session.revoked_at is None:
        session.revoked_at = timezone.now()
        session.save(update_fields=["revoked_at"])
    return Response({"revoked": True, "id": session.id})


_PLATFORM_ACTION_TITLES = {
    "FACTORY_UNIT_REGISTERED": "ثبت سنسورپک جدید",
    "FACTORY_UNIT_RETIRED": "بازنشستگی سنسورپک",
    "FACTORY_UNIT_CREDENTIAL_ROTATED": "چرخش رمز اتصال دستگاه",
    "FACTORY_UNIT_CREDENTIALS_ROTATED": "چرخش رمز اتصال دستگاه",
    "FACTORY_UNIT_ROTATED": "چرخش رمز اتصال دستگاه",
    "FACTORY_UNIT_CLAIM_CODE_REISSUED": "صدور مجدد کد اتصال",
    "FACTORY_UNIT_CLAIM_CODE_ROTATED": "صدور مجدد کد اتصال",
    "FACTORY_UNIT_CLAIM_ROTATED": "صدور مجدد کد اتصال",
    "FACTORY_UNIT_RETIRE_REJECTED": "تلاش ناموفق بازنشستگی سنسورپک",
    "FACTORY_UNIT_ROTATE_REJECTED": "تلاش ناموفق چرخش رمز دستگاه",
    "FACTORY_UNIT_CLAIM_REJECTED": "تلاش ناموفق صدور کد اتصال",
    "PLATFORM_ORG_CREATED": "ایجاد سازمان جدید",
    "PLATFORM_ORG_CREATE_REJECTED": "تلاش ناموفق ایجاد سازمان",
    "PLATFORM_ORG_UPDATED": "ویرایش اطلاعات سازمان",
    "SUPPORT_SESSION_OPENED": "شروع جلسه پشتیبانی",
    "INSTALLATION_JOB_CREATED": "تأیید و ایجاد مأموریت نصب",
    "UNIT_BOUND_BY_INSTALLER": "اتصال سنسورپک به جایگاه",
    "UNIT_REPLACED": "تعویض سخت‌افزار جایگاه",
}


def _platform_audit_summary_fa(row: PlatformAuditLog) -> str:
    details = row.details if isinstance(row.details, dict) else {}
    parts: list[str] = []
    if row.target_id:
        parts.append(f"شناسه: {row.target_id}")
    if details.get("org_name"):
        parts.append(f"سازمان: {details['org_name']}")
    elif details.get("name"):
        parts.append(f"نام: {details['name']}")
    if details.get("hardware_id"):
        parts.append(f"سریال: {details['hardware_id']}")
    if details.get("incident_id"):
        parts.append(f"تیکت: {details['incident_id']}")
    if details.get("reason"):
        parts.append(f"علت: {details['reason']}")
    return " · ".join(parts) if parts else (row.target_type or "عملیات پلتفرم")


@extend_schema(
    tags=[TAG_PLATFORM],
    operation_id="list_platform_audit_logs",
    responses={200: list, **error_responses(401, 403)},
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def platform_audit_logs(request):
    if not getattr(request.user, "is_platform_staff", False):
        return Response({"error": "platform staff required"}, status=403)

    rows = (
        PlatformAuditLog.objects.using(admin_alias())
        .select_related("actor")
        .order_by("-timestamp")[:300]
    )
    return Response(
        [
            {
                "id": str(row.id),
                "timestamp": row.timestamp.isoformat(),
                "jalali_timestamp": format_jalali_datetime(row.timestamp),
                "actor_username": row.actor.username if row.actor else None,
                "actor_display_name": row.actor.username if row.actor else "سیستم",
                "actor_role": row.actor.staff_role if row.actor else None,
                "action": row.action,
                "action_title_fa": _PLATFORM_ACTION_TITLES.get(row.action, row.action),
                "target_type": row.target_type or "",
                "target_id": row.target_id,
                "summary_fa": _platform_audit_summary_fa(row),
                "ip_address": row.ip_address,
                "details": row.details,
            }
            for row in rows
        ]
    )
