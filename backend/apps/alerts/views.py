"""REST views for Alerts, Acknowledgements, Thresholds, Profiles, Mutes, Subscriptions & Exports."""

from __future__ import annotations

import csv
import io
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.accounts.permissions import (
    _claims,
    allowed_slot_ids,
    can_access_group,
    can_access_slot,
    scoped_groups,
)
from apps.alerts.models import (
    AlertInstance,
    AlertSubscription,
    MaintenanceMute,
    SlotThreshold,
    ThresholdProfile,
)
from apps.alerts.serializers import (
    AlertAckRequestSerializer,
    AlertOutSerializer,
    AlertResolveRequestSerializer,
    AlertSubscriptionCreateSerializer,
    AlertSubscriptionOutSerializer,
    ApplyProfileRequestSerializer,
    MaintenanceMuteCreateSerializer,
    MaintenanceMuteOutSerializer,
    SlotThresholdOutSerializer,
    SlotThresholdUpdateSerializer,
    SlotThresholdUpsertSerializer,
    ThresholdProfileCreateSerializer,
    ThresholdProfileOutSerializer,
)
from apps.alerts.services.ack import acknowledge_alert
from apps.alerts.services.notifications import NotificationDispatcher
from apps.alerts.services.thresholds import apply_profile_to_slot
from apps.auditing.models import AccountActivityLog
from apps.common.excel import build_xlsx_bytes, sanitize_spreadsheet_cell
from apps.common.jalali import format_jalali_datetime, format_tehran_iso
from apps.common.schemas import CONFLICT_RESPONSE, TAG_ALERTS, error_responses
from apps.devices.models import SensorGroup, SensorSlot
from apps.tenants.context import tenant_context


def _ctx(request) -> tuple[str | None, set[str], bool]:
    claims = _claims(request)
    org_id = claims.get("org_id")
    roles = set(claims.get("roles", []))
    is_staff_sess = bool(
        request.user.is_authenticated
        and request.user.is_platform_staff
        and (claims.get("support_session") or claims.get("installer_session"))
    )
    return org_id, roles, is_staff_sess


def _alert_out(a: AlertInstance) -> dict:
    return {
        "alert_id": str(a.alert_id),
        "slot_id": a.slot_id,
        "slot_name": a.slot.name if a.slot else None,
        "alert_type": a.alert_type,
        "metric_code": a.metric_code,
        "severity": a.severity,
        "status": a.status,
        "trigger_value": a.trigger_value,
        "threshold_value": a.threshold_value,
        "message": a.message,
        "triggered_at": a.triggered_at.isoformat(),
        "jalali_triggered_at": format_jalali_datetime(a.triggered_at),
        "escalated_tier2_at": a.escalated_tier2_at.isoformat() if a.escalated_tier2_at else None,
        "escalated_tier3_at": a.escalated_tier3_at.isoformat() if a.escalated_tier3_at else None,
        "acknowledged_at": a.acknowledged_at.isoformat() if a.acknowledged_at else None,
        "resolved_at": a.resolved_at.isoformat() if a.resolved_at else None,
        "resolved_reason": a.resolved_reason,
    }


def _filtered_alerts_qs(request, org_id: str, is_staff_sess: bool):
    qs = AlertInstance.objects.select_related("slot").filter(org_id=org_id).order_by("-triggered_at")
    if not is_staff_sess:
        allowed = allowed_slot_ids(request.user, org_id)
        if allowed is not None:
            qs = qs.filter(slot_id__in=allowed)
    status = request.query_params.get("status")
    if status:
        norm = status.strip().upper()
        if norm == "ACTIVE":
            qs = qs.filter(status__startswith="ACTIVE")
        else:
            qs = qs.filter(status=norm)
    slot_id = request.query_params.get("slot_id")
    if slot_id:
        try:
            qs = qs.filter(slot_id=int(slot_id))
        except (TypeError, ValueError):
            raise ValueError("slot_id must be an integer")
    severity = request.query_params.get("severity")
    if severity:
        qs = qs.filter(severity=severity)
    return qs


@extend_schema(
    tags=[TAG_ALERTS],
    operation_id="list_alerts",
    parameters=[
        OpenApiParameter("status", str, OpenApiParameter.QUERY, required=False),
        OpenApiParameter("slot_id", int, OpenApiParameter.QUERY, required=False),
        OpenApiParameter("severity", str, OpenApiParameter.QUERY, required=False),
    ],
    responses={200: AlertOutSerializer(many=True), **error_responses(401, 403)},
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def list_alerts(request):
    org_id, _, is_staff_sess = _ctx(request)
    if not org_id:
        return Response({"error": "no active org"}, status=403)
    try:
        qs = _filtered_alerts_qs(request, org_id, is_staff_sess)
    except ValueError as exc:
        return Response({"error": str(exc)}, status=400)
    return Response([_alert_out(a) for a in qs[:500]])


@extend_schema(
    tags=[TAG_ALERTS],
    operation_id="export_alerts",
    summary="Export scoped organization alerts as CSV or Excel (.xlsx) with Jalali dates",
    parameters=[
        OpenApiParameter("export_format", str, OpenApiParameter.QUERY, required=False),
        OpenApiParameter("status", str, OpenApiParameter.QUERY, required=False),
        OpenApiParameter("slot_id", int, OpenApiParameter.QUERY, required=False),
    ],
    responses={200: bytes, **error_responses(400, 401, 403)},
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def export_alerts(request):
    org_id, _, is_staff_sess = _ctx(request)
    if not org_id:
        return Response({"error": "no active org"}, status=403)

    fmt = (
        request.query_params.get("export_format")
        or request.query_params.get("file_format")
        or "csv"
    ).strip().lower()
    if fmt not in {"csv", "xlsx"}:
        return Response({"error": "export_format must be 'csv' or 'xlsx'"}, status=400)

    try:
        raw_items = list(_filtered_alerts_qs(request, org_id, is_staff_sess)[:5001])
        truncated = len(raw_items) > 5000
        items = raw_items[:5000]
    except ValueError as exc:
        return Response({"error": str(exc)}, status=400)
    headers = [
        "alert_id",
        "slot_id",
        "slot_name",
        "alert_type",
        "metric_code",
        "severity",
        "status",
        "trigger_value",
        "threshold_value",
        "jalali_triggered_tehran",
        "tehran_iso",
        "utc_iso",
        "resolved_at",
        "message",
    ]
    rows = [
        [
            str(a.alert_id),
            a.slot_id,
            a.slot.name if a.slot else "",
            a.alert_type,
            a.metric_code or "",
            a.severity,
            a.status,
            a.trigger_value if a.trigger_value is not None else "",
            a.threshold_value if a.threshold_value is not None else "",
            format_jalali_datetime(a.triggered_at),
            format_tehran_iso(a.triggered_at),
            a.triggered_at.isoformat(),
            a.resolved_at.isoformat() if a.resolved_at else "",
            a.message,
        ]
        for a in items
    ]

    if fmt == "xlsx":
        content = build_xlsx_bytes("Alerts", headers, rows)
        resp = HttpResponse(
            content,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        resp["Content-Disposition"] = 'attachment; filename="parsense-alerts.xlsx"'
        resp["X-Export-Limit"] = "5000"
        resp["X-Export-Truncated"] = "true" if truncated else "false"
        return resp

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([sanitize_spreadsheet_cell(h) for h in headers])
    writer.writerows([[sanitize_spreadsheet_cell(c) for c in row] for row in rows])
    resp = HttpResponse(buf.getvalue().encode("utf-8-sig"), content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = 'attachment; filename="parsense-alerts.csv"'
    resp["X-Export-Limit"] = "5000"
    resp["X-Export-Truncated"] = "true" if truncated else "false"
    return resp


@extend_schema(
    tags=[TAG_ALERTS],
    operation_id="acknowledge_alert",
    parameters=[OpenApiParameter("alert_id", str, OpenApiParameter.PATH)],
    request=AlertAckRequestSerializer,
    responses={200: AlertOutSerializer, 409: CONFLICT_RESPONSE, **error_responses(401, 403, 404)},
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def alert_acknowledge(request, alert_id: UUID):
    org_id, roles, is_staff_sess = _ctx(request)
    if not org_id:
        return Response({"error": "no active org"}, status=403)
    if not ({"owner", "operator"} & roles):
        return Response({"error": "owner or operator role required"}, status=403)

    alert = AlertInstance.objects.select_related("slot").filter(org_id=org_id, alert_id=alert_id).first()
    if alert is None:
        return Response({"error": "alert not found"}, status=404)
    if not is_staff_sess and not can_access_slot(request.user, org_id, alert.slot_id, min_role="operator"):
        return Response({"error": "alert not found"}, status=404)

    try:
        updated = acknowledge_alert(alert, actor=request.user, note=str(request.data.get("note") or ""))
    except ValueError as exc:
        return Response({"error": str(exc)}, status=409)
    updated.slot = alert.slot
    return Response(_alert_out(updated))


@extend_schema(
    tags=[TAG_ALERTS],
    operation_id="resolve_alert",
    parameters=[OpenApiParameter("alert_id", str, OpenApiParameter.PATH)],
    request=AlertResolveRequestSerializer,
    responses={200: AlertOutSerializer, **error_responses(401, 403, 404)},
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def alert_resolve(request, alert_id: UUID):
    org_id, roles, is_staff_sess = _ctx(request)
    if not org_id:
        return Response({"error": "no active org"}, status=403)
    if not ({"owner", "operator"} & roles):
        return Response({"error": "owner or operator role required"}, status=403)

    reason = str(request.data.get("reason") or "manual_resolve").strip() or "manual_resolve"
    already_resolved = False
    resolved_tier = "1"
    with transaction.atomic(), tenant_context(org_id):
        alert = (
            AlertInstance.objects.select_for_update()
            .select_related("slot")
            .filter(org_id=org_id, alert_id=alert_id)
            .first()
        )
        if alert is None:
            return Response({"error": "alert not found"}, status=404)
        if not is_staff_sess and not can_access_slot(
            request.user, org_id, alert.slot_id, min_role="operator"
        ):
            return Response({"error": "alert not found"}, status=404)

        if alert.status == "RESOLVED":
            already_resolved = True
        else:
            resolved_tier = (
                "3"
                if alert.status == "ACTIVE_TIER_3"
                else ("2" if alert.status == "ACTIVE_TIER_2" else "1")
            )
            alert.status = "RESOLVED"
            alert.resolved_at = timezone.now()
            alert.resolved_reason = reason
            alert.save(update_fields=["status", "resolved_at", "resolved_reason"])
            AccountActivityLog.objects.create(
                actor=request.user,
                org_id=org_id,
                slot_id=alert.slot_id,
                action="ALERT_RESOLVED",
                details={"alert_id": str(alert.alert_id), "reason": reason},
            )

    if not already_resolved:
        from apps.alerts.services.redis_keys import alert_paused_key, get_redis_client
        from apps.monitoring.metrics import bump_alert_resolved

        try:
            get_redis_client().delete(alert_paused_key(str(alert.alert_id)))
        except Exception:
            pass
        bump_alert_resolved(resolved_tier)
        NotificationDispatcher.dispatch(
            org_id=str(org_id),
            slot_id=alert.slot_id,
            alert_id=str(alert.alert_id),
            alert_type=alert.alert_type,
            severity=alert.severity,
            status="RESOLVED",
            message=f"Alert resolved ({reason})",
            event="ALERT_RESOLVED",
        )
    return Response(_alert_out(alert))


# ---------------------------------------------------------------------------
# SlotThresholds & ThresholdProfiles
# ---------------------------------------------------------------------------


def _thresh_out(t: SlotThreshold) -> dict:
    return {
        "id": t.id,
        "slot_id": t.slot_id,
        "profile_id": t.profile_id,
        "metric_code": t.metric_code,
        "min_value": t.min_value,
        "max_value": t.max_value,
        "breach_duration_sec": t.breach_duration_sec,
        "hysteresis": t.hysteresis,
        "severity": t.severity,
        "is_enabled": t.is_enabled,
    }


@extend_schema(
    methods=["GET"],
    tags=[TAG_ALERTS],
    operation_id="list_thresholds",
    responses={200: SlotThresholdOutSerializer(many=True), **error_responses(401, 403)},
)
@extend_schema(
    methods=["POST"],
    tags=[TAG_ALERTS],
    operation_id="upsert_slot_threshold",
    request=SlotThresholdUpsertSerializer,
    responses={200: SlotThresholdOutSerializer, **error_responses(400, 401, 403, 404)},
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def thresholds_collection(request):
    org_id, roles, is_staff_sess = _ctx(request)
    if not org_id:
        return Response({"error": "no active org"}, status=403)

    if request.method == "GET":
        qs = SlotThreshold.objects.filter(org_id=org_id).order_by("slot_id", "metric_code")
        if not is_staff_sess:
            allowed = allowed_slot_ids(request.user, org_id)
            if allowed is not None:
                qs = qs.filter(slot_id__in=allowed)
        slot_id = request.query_params.get("slot_id")
        if slot_id:
            try:
                qs = qs.filter(slot_id=int(slot_id))
            except (TypeError, ValueError):
                return Response({"error": "slot_id must be an integer"}, status=400)
        return Response([_thresh_out(t) for t in qs])

    if not ({"owner", "operator"} & roles):
        return Response({"error": "owner or operator role required"}, status=403)

    serializer = SlotThresholdUpsertSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid threshold", "detail": serializer.errors}, status=400)
    data = serializer.validated_data
    slot = SensorSlot.objects.filter(org_id=org_id, pk=data["slot_id"]).first()
    if slot is None or (
        not is_staff_sess and not can_access_slot(request.user, org_id, slot.id, min_role="operator")
    ):
        return Response({"error": "slot not found"}, status=404)

    with transaction.atomic():
        obj, created = SlotThreshold.objects.update_or_create(
            org_id=org_id,
            slot=slot,
            metric_code=data["metric_code"],
            defaults={
                "min_value": data.get("min_value"),
                "max_value": data.get("max_value"),
                "breach_duration_sec": data.get("breach_duration_sec"),
                "hysteresis": data.get("hysteresis"),
                "severity": data.get("severity", "CRITICAL"),
                "is_enabled": data.get("is_enabled", True),
                "updated_by": request.user,
                "updated_at": timezone.now(),
            },
        )
        AccountActivityLog.objects.create(
            actor=request.user,
            org_id=org_id,
            slot=slot,
            action="THRESHOLD_UPDATED",
            details={"metric": obj.metric_code, "min": obj.min_value, "max": obj.max_value},
        )
    return Response(_thresh_out(obj), status=201 if created else 200)


@extend_schema(
    methods=["PATCH"],
    tags=[TAG_ALERTS],
    operation_id="update_threshold",
    parameters=[OpenApiParameter("rule_id", int, OpenApiParameter.PATH)],
    request=SlotThresholdUpdateSerializer,
    responses={200: SlotThresholdOutSerializer, **error_responses(400, 401, 403, 404)},
)
@extend_schema(
    methods=["DELETE"],
    tags=[TAG_ALERTS],
    operation_id="delete_threshold",
    parameters=[OpenApiParameter("rule_id", int, OpenApiParameter.PATH)],
    responses={204: None, **error_responses(401, 403, 404)},
)
@api_view(["PATCH", "DELETE"])
@permission_classes([IsAuthenticated])
def threshold_detail(request, rule_id: int):
    org_id, roles, is_staff_sess = _ctx(request)
    if not org_id:
        return Response({"error": "no active org"}, status=403)
    if not ({"owner", "operator"} & roles):
        return Response({"error": "owner or operator role required"}, status=403)

    rule = SlotThreshold.objects.filter(org_id=org_id, pk=rule_id).first()
    if rule is None or (
        not is_staff_sess and not can_access_slot(request.user, org_id, rule.slot_id, min_role="operator")
    ):
        return Response({"error": "threshold not found"}, status=404)

    if request.method == "DELETE":
        rule.delete()
        return Response(status=204)

    serializer = SlotThresholdUpdateSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid threshold update", "detail": serializer.errors}, status=400)
    data = serializer.validated_data
    for field in ("min_value", "max_value", "breach_duration_sec", "hysteresis", "severity", "is_enabled"):
        if field in data:
            setattr(rule, field, data[field])
    if rule.min_value is not None and rule.max_value is not None and rule.min_value >= rule.max_value:
        return Response({"error": "min_value must be less than max_value"}, status=400)
    rule.updated_by = request.user
    rule.updated_at = timezone.now()
    rule.save()
    return Response(_thresh_out(rule))


@extend_schema(
    methods=["GET"],
    tags=[TAG_ALERTS],
    operation_id="list_threshold_profiles",
    responses={200: ThresholdProfileOutSerializer(many=True), **error_responses(401, 403)},
)
@extend_schema(
    methods=["POST"],
    tags=[TAG_ALERTS],
    operation_id="create_threshold_profile",
    request=ThresholdProfileCreateSerializer,
    responses={201: ThresholdProfileOutSerializer, 409: CONFLICT_RESPONSE, **error_responses(400, 401, 403)},
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def threshold_profiles(request):
    org_id, roles, _ = _ctx(request)
    if not org_id:
        return Response({"error": "no active org"}, status=403)

    if request.method == "GET":
        rows = ThresholdProfile.objects.filter(org_id=org_id).order_by("name")
        return Response(
            [
                {
                    "id": p.id,
                    "name": p.name,
                    "description": p.description,
                    "rules": p.rules,
                    "created_at": p.created_at.isoformat() if p.created_at else None,
                }
                for p in rows
            ]
        )

    if "owner" not in roles:
        return Response({"error": "only org owner may create threshold profiles"}, status=403)
    serializer = ThresholdProfileCreateSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid profile", "detail": serializer.errors}, status=400)
    data = serializer.validated_data
    name = data["name"].strip()
    try:
        p = ThresholdProfile.objects.create(
            org_id=org_id,
            name=name,
            description=data.get("description"),
            rules=data["rules"],
            created_by=request.user,
        )
    except IntegrityError:
        return Response({"error": "profile with this name already exists"}, status=409)
    return Response(
        {
            "id": p.id,
            "name": p.name,
            "description": p.description,
            "rules": p.rules,
            "created_at": p.created_at.isoformat() if p.created_at else None,
        },
        status=201,
    )


@extend_schema(
    tags=[TAG_ALERTS],
    operation_id="apply_slot_threshold_profile",
    parameters=[OpenApiParameter("slot_id", int, OpenApiParameter.PATH)],
    request=ApplyProfileRequestSerializer,
    responses={200: SlotThresholdOutSerializer(many=True), **error_responses(400, 401, 403, 404)},
)
@api_view(["PUT"])
@permission_classes([IsAuthenticated])
def apply_slot_profile(request, slot_id: int):
    org_id, roles, is_staff_sess = _ctx(request)
    if not org_id:
        return Response({"error": "no active org"}, status=403)
    if not ({"owner", "operator"} & roles):
        return Response({"error": "owner or operator role required"}, status=403)

    slot = SensorSlot.objects.filter(org_id=org_id, pk=slot_id).first()
    if slot is None or (
        not is_staff_sess and not can_access_slot(request.user, org_id, slot_id, min_role="operator")
    ):
        return Response({"error": "slot not found"}, status=404)

    serializer = ApplyProfileRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid profile_id", "detail": serializer.errors}, status=400)
    pid = serializer.validated_data["profile_id"]
    profile = ThresholdProfile.objects.filter(org_id=org_id, pk=pid).first()
    if profile is None:
        return Response({"error": "threshold profile not found"}, status=404)

    applied = apply_profile_to_slot(profile, slot, actor=request.user)
    return Response([_thresh_out(t) for t in applied])


# ---------------------------------------------------------------------------
# MaintenanceMutes & AlertSubscriptions
# ---------------------------------------------------------------------------


@extend_schema(
    methods=["GET"],
    tags=[TAG_ALERTS],
    operation_id="list_maintenance_mutes",
    responses={200: MaintenanceMuteOutSerializer(many=True), **error_responses(401, 403)},
)
@extend_schema(
    methods=["POST"],
    tags=[TAG_ALERTS],
    operation_id="create_maintenance_mute",
    request=MaintenanceMuteCreateSerializer,
    responses={201: MaintenanceMuteOutSerializer, **error_responses(400, 401, 403)},
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def maintenance_mutes(request):
    org_id, roles, is_staff_sess = _ctx(request)
    if not org_id:
        return Response({"error": "no active org"}, status=403)

    if request.method == "GET":
        qs = MaintenanceMute.objects.filter(org_id=org_id)
        if not is_staff_sess and "owner" not in roles:
            allowed_s = allowed_slot_ids(request.user, org_id)
            allowed_g_qs = scoped_groups(request.user, org_id)
            if allowed_s is not None or allowed_g_qs is not None:
                scope_q = Q(group_id__isnull=True, slot_id__isnull=True)
                if allowed_s is not None:
                    scope_q |= Q(slot_id__in=allowed_s)
                if allowed_g_qs is not None:
                    scope_q |= Q(group_id__in=list(allowed_g_qs.values_list("id", flat=True)))
                qs = qs.filter(scope_q)
        rows = qs.order_by("-starts_at")[:200]
        return Response(
            [
                {
                    "id": m.id,
                    "group_id": m.group_id,
                    "slot_id": m.slot_id,
                    "starts_at": m.starts_at.isoformat(),
                    "ends_at": m.ends_at.isoformat(),
                    "reason": m.reason,
                }
                for m in rows
            ]
        )

    if not ({"owner", "operator"} & roles):
        return Response({"error": "owner or operator role required"}, status=403)

    serializer = MaintenanceMuteCreateSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid mute payload", "detail": serializer.errors}, status=400)
    data = serializer.validated_data
    if data["ends_at"] <= data["starts_at"]:
        return Response({"error": "ends_at must be after starts_at"}, status=400)

    group_id = data.get("group_id")
    slot_id = data.get("slot_id")
    if group_id is None and slot_id is None and "owner" not in roles:
        return Response({"error": "only owner may create org-wide mute"}, status=403)
    if slot_id is not None and (
        not SensorSlot.objects.filter(org_id=org_id, pk=slot_id).exists()
        or (not is_staff_sess and not can_access_slot(request.user, org_id, slot_id, min_role="operator"))
    ):
        return Response({"error": "slot not found or outside scope"}, status=404)
    if group_id is not None and (
        not SensorGroup.objects.filter(org_id=org_id, pk=group_id).exists()
        or (not is_staff_sess and not can_access_group(request.user, org_id, group_id, min_role="operator"))
    ):
        return Response({"error": "group not found or outside scope"}, status=404)

    mute = MaintenanceMute.objects.create(
        org_id=org_id,
        group_id=group_id,
        slot_id=slot_id,
        starts_at=data["starts_at"],
        ends_at=data["ends_at"],
        reason=data["reason"].strip(),
        created_by=request.user,
    )
    return Response(
        {
            "id": mute.id,
            "group_id": mute.group_id,
            "slot_id": mute.slot_id,
            "starts_at": mute.starts_at.isoformat(),
            "ends_at": mute.ends_at.isoformat(),
            "reason": mute.reason,
        },
        status=201,
    )


@extend_schema(
    tags=[TAG_ALERTS],
    operation_id="delete_maintenance_mute",
    parameters=[OpenApiParameter("mute_id", int, OpenApiParameter.PATH)],
    responses={204: None, **error_responses(401, 403, 404)},
)
@api_view(["DELETE"])
@permission_classes([IsAuthenticated])
def maintenance_mute_delete(request, mute_id: int):
    org_id, roles, _ = _ctx(request)
    if not org_id:
        return Response({"error": "no active org"}, status=403)
    if not ({"owner", "operator"} & roles):
        return Response({"error": "owner or operator role required"}, status=403)
    mute = MaintenanceMute.objects.filter(org_id=org_id, pk=mute_id).first()
    if mute is None:
        return Response({"error": "mute not found"}, status=404)
    if mute.slot_id is None and mute.group_id is None:
        if "owner" not in roles:
            return Response({"error": "only owner may delete org-wide mutes"}, status=403)
    if mute.slot_id is not None and not can_access_slot(
        request.user, org_id, mute.slot_id, min_role="operator"
    ):
        return Response({"error": "slot outside scope"}, status=403)
    if mute.group_id is not None and not can_access_group(
        request.user, org_id, mute.group_id, min_role="operator"
    ):
        return Response({"error": "group outside scope"}, status=403)
    mute.delete()
    return Response(status=204)


@extend_schema(
    methods=["GET"],
    tags=[TAG_ALERTS],
    operation_id="list_alert_subscriptions",
    responses={200: AlertSubscriptionOutSerializer(many=True), **error_responses(401, 403)},
)
@extend_schema(
    methods=["POST"],
    tags=[TAG_ALERTS],
    operation_id="create_alert_subscription",
    request=AlertSubscriptionCreateSerializer,
    responses={201: AlertSubscriptionOutSerializer, **error_responses(400, 401, 403)},
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def alert_subscriptions(request):
    org_id, roles, _ = _ctx(request)
    if not org_id:
        return Response({"error": "no active org"}, status=403)

    if request.method == "GET":
        qs = AlertSubscription.objects.filter(org_id=org_id)
        if "owner" not in roles:
            qs = qs.filter(user=request.user)
        return Response(
            [
                {
                    "id": s.id,
                    "user_id": s.user_id,
                    "group_id": s.group_id,
                    "slot_id": s.slot_id,
                    "min_severity": s.min_severity,
                    "channels": s.channels,
                    "is_enabled": s.is_enabled,
                }
                for s in qs.order_by("id")
            ]
        )

    serializer = AlertSubscriptionCreateSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid subscription", "detail": serializer.errors}, status=400)
    data = serializer.validated_data
    slot_id = data.get("slot_id")
    group_id = data.get("group_id")
    if slot_id is not None and not can_access_slot(request.user, org_id, slot_id):
        return Response({"error": "slot outside scope"}, status=403)
    if group_id is not None and not can_access_group(request.user, org_id, group_id):
        return Response({"error": "group outside scope"}, status=403)

    sub = AlertSubscription.objects.create(
        org_id=org_id,
        user=request.user,
        group_id=group_id,
        slot_id=slot_id,
        min_severity=data["min_severity"],
        channels=data["channels"],
        is_enabled=data["is_enabled"],
    )
    return Response(
        {
            "id": sub.id,
            "user_id": sub.user_id,
            "group_id": sub.group_id,
            "slot_id": sub.slot_id,
            "min_severity": sub.min_severity,
            "channels": sub.channels,
            "is_enabled": sub.is_enabled,
        },
        status=201,
    )


@extend_schema(
    tags=[TAG_ALERTS],
    operation_id="delete_alert_subscription",
    parameters=[OpenApiParameter("sub_id", int, OpenApiParameter.PATH)],
    responses={204: None, **error_responses(401, 403, 404)},
)
@api_view(["DELETE"])
@permission_classes([IsAuthenticated])
def alert_subscription_delete(request, sub_id: int):
    org_id, roles, _ = _ctx(request)
    if not org_id:
        return Response({"error": "no active org"}, status=403)
    sub = AlertSubscription.objects.filter(org_id=org_id, pk=sub_id).first()
    if sub is None:
        return Response({"error": "subscription not found"}, status=404)
    if sub.user_id != request.user.id and "owner" not in roles:
        return Response({"error": "forbidden"}, status=403)
    sub.delete()
    return Response(status=204)
