"""Public & observability monitoring endpoints: /health/, /hardware/time/, /status/, /metrics/."""

from __future__ import annotations

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import connection
from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.common.schemas import TAG_OPS, error_responses
from apps.monitoring.metrics import _metrics_redis, refresh_gauges
from apps.monitoring.serializers import (
    HardwareTimeResponseSerializer,
    HealthResponseSerializer,
    StatusPageResponseSerializer,
)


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
