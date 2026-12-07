"""Public & observability monitoring endpoints: /health/, /hardware/time/, /status/, /metrics/."""

from __future__ import annotations

import logging

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import connection
from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
    throttle_classes,
)
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.common.schemas import TAG_OPS, error_responses
from apps.monitoring.error_reporting import report_frontend_error, sanitize_text
from apps.monitoring.metrics import _metrics_redis, refresh_gauges
from apps.monitoring.ops_throttles import ClientErrorRateThrottle
from apps.monitoring.serializers import (
    ClientErrorAcceptedSerializer,
    ClientErrorReportSerializer,
    HardwareTimeResponseSerializer,
    HealthResponseSerializer,
    StatusPageResponseSerializer,
)

logger = logging.getLogger(__name__)


@extend_schema(
    tags=[TAG_OPS],
    operation_id="health_check",
    summary="Deep health check (PostgreSQL + Redis)",
    auth=[],
    responses={200: HealthResponseSerializer, 503: HealthResponseSerializer},
)
@api_view(["GET"])
@permission_classes([AllowAny])
def health(request):
    db_status = "ok"
    redis_status = "ok"
    ok = True

    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:
        db_status = "error"
        ok = False

    try:
        r = _metrics_redis()
        r.ping()
    except Exception:
        redis_status = "error"
        ok = False

    return Response(
        {
            "status": "ok" if ok else "degraded",
            "db": db_status,
            "redis": redis_status,
            "timestamp": timezone.now().isoformat(),
        },
        status=200 if ok else 503,
    )


@extend_schema(
    tags=[TAG_OPS],
    operation_id="hardware_time",
    summary="Compact UTC Unix timestamp endpoint",
    auth=[],
    responses={200: HardwareTimeResponseSerializer},
)
@api_view(["GET"])
@permission_classes([AllowAny])
def hardware_time(request):
    now = timezone.now()
    return Response({"ts": int(now.timestamp()), "iso": now.isoformat()})


@extend_schema(
    tags=[TAG_OPS],
    operation_id="status_page",
    summary="Public platform operational status summary",
    auth=[],
    responses={200: StatusPageResponseSerializer},
)
@api_view(["GET"])
@permission_classes([AllowAny])
def status_page(request):
    db_ok = True
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:
        db_ok = False

    redis_ok = True
    try:
        _metrics_redis().ping()
    except Exception:
        redis_ok = False

    overall = "operational" if (db_ok and redis_ok) else "degraded"
    return Response(
        {
            "status": overall,
            "version": "1.0.0",
            "components": {
                "api": "operational",
                "database": "operational" if db_ok else "outage",
                "redis": "operational" if redis_ok else "outage",
            },
            "timestamp": timezone.now().isoformat(),
        }
    )


def metrics(request):
    """Plain Django Prometheus text exposition endpoint (scraped internally by Prometheus)."""
    refresh_gauges()
    data = generate_latest()
    return HttpResponse(data, content_type=CONTENT_TYPE_LATEST)


@extend_schema(
    tags=[TAG_OPS],
    operation_id="report_client_error",
    summary="Ingest sanitized frontend/React errors for Telegram alerting",
    auth=[],
    request=ClientErrorReportSerializer,
    responses={202: ClientErrorAcceptedSerializer, **error_responses(400)},
)
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([ClientErrorRateThrottle])
def client_error_report(request):
    """Accept browser/React error reports and forward sanitized summaries to Telegram."""
    serializer = ClientErrorReportSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(
            {"error": "invalid_client_error_payload", "detail": serializer.errors},
            status=400,
        )

    claims = getattr(request, "jwt_claims", None)
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    ip = (forwarded.split(",")[0].strip() if forwarded else request.META.get("REMOTE_ADDR")) or ""
    request_meta = {
        "ip": ip,
        "ua": sanitize_text(request.META.get("HTTP_USER_AGENT", ""), max_len=120),
        "org_id": claims.get("org_id") if isinstance(claims, dict) else None,
        "user_id": claims.get("user_id") if isinstance(claims, dict) else None,
    }
    res = report_frontend_error(serializer.validated_data, request_meta=request_meta)
    logger.warning(
        "frontend_client_error fp=%s kind=%s name=%s route=%s msg=%s",
        res.get("fingerprint") or "",
        serializer.validated_data.get("kind"),
        serializer.validated_data.get("name"),
        serializer.validated_data.get("route"),
        sanitize_text(serializer.validated_data.get("message", ""), max_len=240),
    )
    return Response(
        {"accepted": True, "fingerprint": str(res.get("fingerprint") or "")},
        status=202,
    )
