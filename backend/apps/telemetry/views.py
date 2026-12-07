"""Telemetry REST views — catalog, history, latest, hourly aggregates & Jalali CSV/XLSX exports."""

from __future__ import annotations

import csv
import io

from django.http import HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.accounts.permissions import _claims, can_access_slot
from apps.common.excel import build_xlsx_bytes, sanitize_spreadsheet_cell
from apps.common.jalali import format_jalali_datetime, format_tehran_iso
from apps.common.schemas import TAG_TELEMETRY, error_responses
from apps.devices.models import SensorSlot
from apps.telemetry.models import MetricHourlyAggregate, SensorMetricType, SensorTelemetry
from apps.telemetry.serializers import (
    MetricHourlyOutSerializer,
    MetricTypeOutSerializer,
    TelemetryPointSerializer,
)


def _parse_query_dt(raw: str):
    dt = parse_datetime(raw)
    if dt is None:
        return None
    if timezone.is_naive(dt):
        return timezone.make_aware(dt, timezone.get_current_timezone())
    return dt


def _slot_scoped_check(request, slot_id: int) -> tuple[str | None, SensorSlot | None, Response | None]:
    claims = _claims(request)
    org_id = claims.get("org_id")
    if not org_id:
        return None, None, Response({"error": "no active org"}, status=403)
    slot = SensorSlot.objects.filter(org_id=org_id, pk=slot_id).first()
    if slot is None:
        return None, None, Response({"error": "slot not found"}, status=404)
    if not (claims.get("support_session") or claims.get("installer_session")):
        if not can_access_slot(request.user, org_id, slot.pk):
            return None, None, Response({"error": "slot not found"}, status=404)
    return str(org_id), slot, None


def _point_out(row: SensorTelemetry) -> dict:
    return {
        "server_received_ts": row.server_received_ts.isoformat(),
        "device_ts": row.device_ts.isoformat(),
        "jalali_ts": format_jalali_datetime(row.device_ts),
        "slot_id": row.slot_id,
        "unit_id": row.unit_id,
        "metrics": dict(row.metrics or {}),
        "sensor_errors": list(row.sensor_errors or []),
        "clock_drift": bool(row.clock_drift),
    }


@extend_schema(
    tags=[TAG_TELEMETRY],
    operation_id="list_metric_types",
    summary="List supported environmental metric definitions",
    responses={200: MetricTypeOutSerializer(many=True), **error_responses(401)},
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def list_metrics(request):
    rows = SensorMetricType.objects.order_by("metric_key")
    return Response(
        [
            {
                "metric_key": m.metric_key,
                "display_name": m.display_name,
                "unit": m.unit,
                "value_type": m.value_type,
                "is_tier1": m.is_tier1,
                "icon_name": m.icon_name,
            }
            for m in rows
        ]
    )


@extend_schema(
    tags=[TAG_TELEMETRY],
    operation_id="slot_telemetry_history",
    parameters=[
        OpenApiParameter("slot_id", int, OpenApiParameter.PATH),
        OpenApiParameter("start", str, OpenApiParameter.QUERY, required=False),
        OpenApiParameter("end", str, OpenApiParameter.QUERY, required=False),
        OpenApiParameter("limit", int, OpenApiParameter.QUERY, required=False),
    ],
    responses={200: TelemetryPointSerializer(many=True), **error_responses(400, 401, 403, 404)},
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def slot_telemetry_history(request, slot_id: int):
    org_id, slot, err = _slot_scoped_check(request, slot_id)
    if err is not None:
        return err

    qs = SensorTelemetry.objects.filter(org_id=org_id, slot_id=slot.id).order_by(
        "-server_received_ts"
    )
    start_raw = request.query_params.get("start")
    end_raw = request.query_params.get("end")
    if start_raw:
        dt = _parse_query_dt(start_raw)
        if dt is None:
            return Response({"error": "invalid start timestamp"}, status=400)
        qs = qs.filter(server_received_ts__gte=dt)
    if end_raw:
        dt = _parse_query_dt(end_raw)
        if dt is None:
            return Response({"error": "invalid end timestamp"}, status=400)
        qs = qs.filter(server_received_ts__lte=dt)

    try:
        limit = max(1, min(2000, int(request.query_params.get("limit", "200"))))
    except ValueError:
        limit = 200
    return Response([_point_out(r) for r in qs[:limit]])


@extend_schema(
    tags=[TAG_TELEMETRY],
    operation_id="slot_telemetry_latest",
    parameters=[OpenApiParameter("slot_id", int, OpenApiParameter.PATH)],
    responses={200: TelemetryPointSerializer, **error_responses(401, 403, 404)},
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def slot_telemetry_latest(request, slot_id: int):
    org_id, slot, err = _slot_scoped_check(request, slot_id)
    if err is not None:
        return err
    latest = (
        SensorTelemetry.objects.filter(org_id=org_id, slot_id=slot.id)
        .order_by("-server_received_ts")
        .first()
    )
    if latest is None:
        return Response({"error": "no telemetry recorded yet for slot"}, status=404)
    return Response(_point_out(latest))


@extend_schema(
    tags=[TAG_TELEMETRY],
    operation_id="slot_telemetry_aggregates",
    parameters=[
        OpenApiParameter("slot_id", int, OpenApiParameter.PATH),
        OpenApiParameter("metric", str, OpenApiParameter.QUERY, required=False),
        OpenApiParameter("start", str, OpenApiParameter.QUERY, required=False),
        OpenApiParameter("end", str, OpenApiParameter.QUERY, required=False),
    ],
    responses={200: MetricHourlyOutSerializer(many=True), **error_responses(400, 401, 403, 404)},
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def slot_telemetry_aggregates(request, slot_id: int):
    org_id, slot, err = _slot_scoped_check(request, slot_id)
    if err is not None:
        return err

    qs = MetricHourlyAggregate.objects.filter(org_id=org_id, slot_id=slot.id).order_by("-bucket_hr")
    metric = request.query_params.get("metric")
    if metric:
        qs = qs.filter(metric_id=metric)
    start_raw = request.query_params.get("start")
    if start_raw:
        dt = _parse_query_dt(start_raw)
        if dt is None:
            return Response({"error": "invalid start timestamp"}, status=400)
        qs = qs.filter(bucket_hr__gte=dt)
    end_raw = request.query_params.get("end")
    if end_raw:
        dt = _parse_query_dt(end_raw)
        if dt is None:
            return Response({"error": "invalid end timestamp"}, status=400)
        qs = qs.filter(bucket_hr__lte=dt)

    return Response(
        [
            {
                "bucket_hr": a.bucket_hr.isoformat(),
                "jalali_bucket": format_jalali_datetime(a.bucket_hr),
                "slot_id": a.slot_id,
                "metric_key": a.metric_id,
                "avg_val": float(a.avg_val) if a.avg_val is not None else None,
                "min_val": float(a.min_val) if a.min_val is not None else None,
                "max_val": float(a.max_val) if a.max_val is not None else None,
                "stddev_val": float(a.stddev_val) if a.stddev_val is not None else None,
                "sample_count": a.sample_count,
                "high_variance": a.high_variance,
            }
            for a in qs[:500]
        ]
    )


@extend_schema(
    tags=[TAG_TELEMETRY],
    operation_id="export_slot_telemetry",
    summary="Export slot telemetry as CSV or Excel (.xlsx) with Jalali (Asia/Tehran) dates",
    parameters=[
        OpenApiParameter("slot_id", int, OpenApiParameter.PATH),
        OpenApiParameter("export_format", str, OpenApiParameter.QUERY, required=False),
        OpenApiParameter("start", str, OpenApiParameter.QUERY, required=False),
        OpenApiParameter("end", str, OpenApiParameter.QUERY, required=False),
    ],
    responses={200: bytes, **error_responses(400, 401, 403, 404)},
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def slot_telemetry_export(request, slot_id: int):
    org_id, slot, err = _slot_scoped_check(request, slot_id)
    if err is not None:
        return err

    fmt = (
        request.query_params.get("export_format")
        or request.query_params.get("file_format")
        or "csv"
    ).strip().lower()
    if fmt not in {"csv", "xlsx"}:
        return Response({"error": "export_format must be 'csv' or 'xlsx'"}, status=400)

    qs = SensorTelemetry.objects.filter(org_id=org_id, slot_id=slot.id).order_by("-server_received_ts")
    start_raw = request.query_params.get("start")
    end_raw = request.query_params.get("end")
    if start_raw:
        dt = _parse_query_dt(start_raw)
        if dt is None:
            return Response({"error": "invalid start timestamp"}, status=400)
        qs = qs.filter(server_received_ts__gte=dt)
    if end_raw:
        dt = _parse_query_dt(end_raw)
        if dt is None:
            return Response({"error": "invalid end timestamp"}, status=400)
        qs = qs.filter(server_received_ts__lte=dt)

    items = list(qs[:5000])
    has_pressure = "pressure" in (slot.supported_metrics or []) or any(
        "pressure" in (r.metrics or {}) for r in items
    )

    headers = [
        "slot_id",
        "slot_name",
        "unit_id",
        "jalali_datetime_tehran",
        "tehran_iso",
        "utc_iso",
        "temp_c",
        "humidity_pct",
    ]
    if has_pressure:
        headers.append("pressure_hpa")
    headers.extend(["sensor_errors", "clock_drift"])

    rows: list[list] = []
    for r in items:
        m = r.metrics or {}
        row = [
            slot.id,
            slot.name,
            r.unit_id or "",
            format_jalali_datetime(r.device_ts),
            format_tehran_iso(r.device_ts),
            r.device_ts.isoformat(),
            m.get("temp", ""),
            m.get("humidity", ""),
        ]
        if has_pressure:
            row.append(m.get("pressure", ""))
        row.extend([",".join(r.sensor_errors or []), "yes" if r.clock_drift else "no"])
        rows.append(row)

    if fmt == "xlsx":
        content = build_xlsx_bytes(f"Slot {slot.id}", headers, rows)
        resp = HttpResponse(
            content,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        resp["Content-Disposition"] = f'attachment; filename="parsense-slot-{slot.id}.xlsx"'
        return resp

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([sanitize_spreadsheet_cell(h) for h in headers])
    writer.writerows([[sanitize_spreadsheet_cell(c) for c in row] for row in rows])
    resp = HttpResponse(buf.getvalue().encode("utf-8-sig"), content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="parsense-slot-{slot.id}.csv"'
    return resp
