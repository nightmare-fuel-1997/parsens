"""Telemetry REST views — catalog, history, latest, hourly aggregates & Jalali CSV/XLSX exports."""

from __future__ import annotations

import csv
import io
from datetime import timedelta

from django.http import HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.accounts.permissions import _claims, can_access_slot, scoped_slots
from apps.alerts.models import ALERT_METRIC_CODES, AlertInstance, SlotThreshold
from apps.common.excel import build_xlsx_bytes, sanitize_spreadsheet_cell
from apps.common.jalali import (
    TEHRAN_TZ,
    format_jalali_datetime,
    format_tehran_iso,
    gregorian_to_jalali,
)
from apps.common.schemas import TAG_TELEMETRY, error_responses
from apps.devices.models import SensorSlot
from apps.telemetry.models import MetricHourlyAggregate, SensorMetricType, SensorTelemetry
from apps.telemetry.serializers import (
    MetricHourlyOutSerializer,
    MetricTypeOutSerializer,
    SlotsTelemetrySummaryOutSerializer,
    TelemetryPointSerializer,
    TelemetryReportSummaryOutSerializer,
)

_JALALI_MONTHS = (
    "فروردین",
    "اردیبهشت",
    "خرداد",
    "تیر",
    "مرداد",
    "شهریور",
    "مهر",
    "آبان",
    "آذر",
    "دی",
    "بهمن",
    "اسفند",
)


def _format_jalali_short(dt) -> str:
    local_dt = dt.astimezone(TEHRAN_TZ)
    _jy, jm, jd = gregorian_to_jalali(local_dt.year, local_dt.month, local_dt.day)
    return f"{jd} {_JALALI_MONTHS[jm - 1]}"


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

    raw_items = list(qs[:5001])
    truncated = len(raw_items) > 5000
    items = raw_items[:5000]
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
        resp["X-Export-Limit"] = "5000"
        resp["X-Export-Truncated"] = "true" if truncated else "false"
        return resp

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([sanitize_spreadsheet_cell(h) for h in headers])
    writer.writerows([[sanitize_spreadsheet_cell(c) for c in row] for row in rows])
    resp = HttpResponse(buf.getvalue().encode("utf-8-sig"), content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="parsense-slot-{slot.id}.csv"'
    resp["X-Export-Limit"] = "5000"
    resp["X-Export-Truncated"] = "true" if truncated else "false"
    return resp


def _visible_slots_qs(request):
    claims = _claims(request)
    org_id = claims.get("org_id")
    if not org_id:
        return None, Response({"error": "no active org"}, status=403)
    is_staff_sess = bool(
        request.user.is_authenticated
        and request.user.is_platform_staff
        and (claims.get("support_session") or claims.get("installer_session"))
    )
    qs = None if is_staff_sess else scoped_slots(request.user, org_id)
    if qs is None:
        qs = SensorSlot.objects.filter(org_id=org_id)
    return (str(org_id), qs), None


@extend_schema(
    tags=[TAG_TELEMETRY],
    operation_id="slots_telemetry_summary",
    summary="Batch latest reading and compact recent series for visible SensorSlots",
    parameters=[
        OpenApiParameter("limit", int, OpenApiParameter.QUERY, required=False),
        OpenApiParameter("slot_ids", str, OpenApiParameter.QUERY, required=False),
    ],
    responses={200: SlotsTelemetrySummaryOutSerializer, **error_responses(400, 401, 403)},
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def slots_telemetry_summary(request):
    scoped, err = _visible_slots_qs(request)
    if err is not None:
        return err
    org_id, qs = scoped

    try:
        limit = max(0, min(100, int(request.query_params.get("limit", "24"))))
    except ValueError:
        limit = 24

    slot_ids_raw = request.query_params.get("slot_ids")
    if slot_ids_raw:
        try:
            req_ids = [int(x.strip()) for x in slot_ids_raw.split(",") if x.strip()]
        except ValueError:
            return Response({"error": "invalid slot_ids"}, status=400)
        qs = qs.filter(id__in=req_ids)

    slot_ids = list(
        qs.exclude(provisioning_status="PENDING_INSTALLATION").values_list("id", flat=True)
    )
    if not slot_ids:
        return Response({"items": {}})

    per_slot_keep = max(1, limit)
    fetch_cap = min(10000, max(250, len(slot_ids) * per_slot_keep * 4))
    recent_rows = list(
        SensorTelemetry.objects.filter(org_id=org_id, slot_id__in=slot_ids)
        .order_by("-server_received_ts")[:fetch_cap]
    )

    by_slot: dict[int, list[SensorTelemetry]] = {sid: [] for sid in slot_ids}
    for row in recent_rows:
        bucket = by_slot.get(row.slot_id)
        if bucket is not None and len(bucket) < per_slot_keep:
            bucket.append(row)

    missing_ids = [sid for sid, rows in by_slot.items() if not rows]
    for sid in missing_ids:
        fallback = (
            SensorTelemetry.objects.filter(org_id=org_id, slot_id=sid)
            .order_by("-server_received_ts")
            .first()
        )
        if fallback is not None:
            by_slot[sid] = [fallback]

    items = {}
    for sid in slot_ids:
        rows = by_slot.get(sid, [])
        items[str(sid)] = {
            "latest": _point_out(rows[0]) if rows else None,
            "series": [_point_out(r) for r in reversed(rows[:limit])] if limit > 0 else [],
        }
    return Response({"items": items})


@extend_schema(
    tags=[TAG_TELEMETRY],
    operation_id="telemetry_report_summary",
    summary="Real aggregated telemetry & alert summary across visible slots for ReportsPage",
    parameters=[
        OpenApiParameter("preset", str, OpenApiParameter.QUERY, required=False),
        OpenApiParameter("metric", str, OpenApiParameter.QUERY, required=False),
        OpenApiParameter("granularity", str, OpenApiParameter.QUERY, required=False),
        OpenApiParameter("group_id", int, OpenApiParameter.QUERY, required=False),
        OpenApiParameter("slot_id", int, OpenApiParameter.QUERY, required=False),
    ],
    responses={200: TelemetryReportSummaryOutSerializer, **error_responses(400, 401, 403)},
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def telemetry_report_summary(request):
    scoped, err = _visible_slots_qs(request)
    if err is not None:
        return err
    org_id, qs = scoped

    preset = (request.query_params.get("preset") or "7d").strip().lower()
    if preset not in {"today", "7d", "30d"}:
        return Response({"error": "preset must be today, 7d, or 30d"}, status=400)

    metric = (request.query_params.get("metric") or "temp").strip().lower()
    if metric not in ALERT_METRIC_CODES:
        return Response({"error": "unsupported metric"}, status=400)

    granularity = (request.query_params.get("granularity") or "daily").strip().lower()
    if granularity not in {"daily", "hourly", "raw"}:
        return Response({"error": "granularity must be daily, hourly, or raw"}, status=400)

    group_raw = request.query_params.get("group_id")
    if group_raw:
        try:
            qs = qs.filter(group_id=int(group_raw))
        except ValueError:
            return Response({"error": "invalid group_id"}, status=400)

    slot_raw = request.query_params.get("slot_id")
    if slot_raw:
        try:
            qs = qs.filter(pk=int(slot_raw))
        except ValueError:
            return Response({"error": "invalid slot_id"}, status=400)

    slots = list(qs.order_by("id"))
    num_days = 1 if preset == "today" else (7 if preset == "7d" else 30)
    now_local = timezone.now().astimezone(TEHRAN_TZ)
    end_date_local = now_local.date()
    start_date_local = end_date_local - timedelta(days=num_days - 1)
    start_local = now_local.replace(
        year=start_date_local.year,
        month=start_date_local.month,
        day=start_date_local.day,
        hour=0,
        minute=0,
        second=0,
        microsecond=0,
    )
    end_jy, end_jm, end_jd = gregorian_to_jalali(end_date_local.year, end_date_local.month, end_date_local.day)
    _s_jy, s_jm, s_jd = gregorian_to_jalali(start_date_local.year, start_date_local.month, start_date_local.day)
    span_label = (
        f"{end_jd} {_JALALI_MONTHS[end_jm - 1]} {end_jy}"
        if num_days == 1
        else f"{s_jd} {_JALALI_MONTHS[s_jm - 1]} تا {end_jd} {_JALALI_MONTHS[end_jm - 1]} {end_jy}"
    )

    eligible_slots = [
        s
        for s in slots
        if metric != "pressure" or "pressure" in (s.supported_metrics or [])
    ]
    slot_ids = [s.id for s in eligible_slots]

    if not slot_ids:
        day_list = [
            {
                "label": _format_jalali_short(start_local + timedelta(days=d)),
                "min": None,
                "avg": None,
                "max": None,
                "alerts": 0,
            }
            for d in range(num_days)
        ]
        return Response(
            {
                "span_label": span_label,
                "start_iso": start_local.isoformat(),
                "threshold_value": None,
                "kpis": {"avg": None, "min": None, "max": None, "alerts": 0},
                "days": day_list,
                "slots": [],
            }
        )

    thresholds = {
        t.slot_id: (t.min_value, t.max_value)
        for t in SlotThreshold.objects.filter(
            org_id=org_id, slot_id__in=slot_ids, metric_code=metric, is_enabled=True
        )
    }
    threshold_maxes = [v[1] for v in thresholds.values() if v[1] is not None]
    threshold_line = round(sum(threshold_maxes) / len(threshold_maxes), 2) if threshold_maxes else None

    alert_rows = list(
        AlertInstance.objects.filter(
            org_id=org_id, slot_id__in=slot_ids, triggered_at__gte=start_local
        ).values("slot_id", "triggered_at")
    )
    alerts_by_slot: dict[int, int] = {}
    alerts_by_day: dict = {}
    for a in alert_rows:
        alerts_by_slot[a["slot_id"]] = alerts_by_slot.get(a["slot_id"], 0) + 1
        d_key = a["triggered_at"].astimezone(TEHRAN_TZ).date()
        alerts_by_day[d_key] = alerts_by_day.get(d_key, 0) + 1

    day_stats: dict = {}
    slot_stats: dict[int, dict] = {
        s.id: {
            "sum": 0.0,
            "weight": 0,
            "min": None,
            "max": None,
            "samples": 0,
            "out_of_range_samples": 0,
        }
        for s in eligible_slots
    }

    def _acc(d_key, sid: int, v_avg: float, v_min: float, v_max: float, weight: int, out_of_range: int):
        ds = day_stats.setdefault(d_key, {"sum": 0.0, "weight": 0, "min": None, "max": None})
        ds["sum"] += v_avg * weight
        ds["weight"] += weight
        ds["min"] = v_min if ds["min"] is None else min(ds["min"], v_min)
        ds["max"] = v_max if ds["max"] is None else max(ds["max"], v_max)

        ss = slot_stats[sid]
        ss["sum"] += v_avg * weight
        ss["weight"] += weight
        ss["samples"] += weight
        ss["out_of_range_samples"] += out_of_range
        ss["min"] = v_min if ss["min"] is None else min(ss["min"], v_min)
        ss["max"] = v_max if ss["max"] is None else max(ss["max"], v_max)

    agg_rows = []
    if granularity != "raw":
        agg_rows = list(
            MetricHourlyAggregate.objects.filter(
                org_id=org_id,
                slot_id__in=slot_ids,
                metric_id=metric,
                bucket_hr__gte=start_local,
            ).values("bucket_hr", "slot_id", "avg_val", "min_val", "max_val", "sample_count")
        )

    if agg_rows:
        for row in agg_rows:
            if row["avg_val"] is None:
                continue
            avg_v = float(row["avg_val"])
            min_v = float(row["min_val"] if row["min_val"] is not None else avg_v)
            max_v = float(row["max_val"] if row["max_val"] is not None else avg_v)
            cnt = max(1, int(row["sample_count"] or 1))
            d_key = row["bucket_hr"].astimezone(TEHRAN_TZ).date()
            lo, hi = thresholds.get(row["slot_id"], (None, None))
            oor = cnt if ((hi is not None and max_v > hi) or (lo is not None and min_v < lo)) else 0
            _acc(d_key, row["slot_id"], avg_v, min_v, max_v, cnt, oor)
    else:
        raw_rows = (
            SensorTelemetry.objects.filter(
                org_id=org_id,
                slot_id__in=slot_ids,
                server_received_ts__gte=start_local,
            )
            .order_by("server_received_ts")
            .values("slot_id", "server_received_ts", "metrics")[:10000]
        )
        for row in raw_rows:
            m_dict = row["metrics"] or {}
            raw_v = m_dict.get(metric)
            if raw_v is None:
                continue
            val = float(raw_v)
            d_key = row["server_received_ts"].astimezone(TEHRAN_TZ).date()
            lo, hi = thresholds.get(row["slot_id"], (None, None))
            oor = 1 if ((hi is not None and val > hi) or (lo is not None and val < lo)) else 0
            _acc(d_key, row["slot_id"], val, val, val, 1, oor)

    elapsed_sec = max(60, int((now_local - start_local).total_seconds()))
    slot_rows_out = []
    for s in eligible_slots:
        st = slot_stats[s.id]
        interval = max(15, int(s.report_interval_sec or 60))
        expected = max(1, elapsed_sec / interval)
        completeness = min(100.0, round((st["samples"] / expected) * 100.0, 1)) if st["samples"] > 0 else 0.0
        oor_min = int(round((st["out_of_range_samples"] * interval) / 60.0))
        slot_rows_out.append(
            {
                "slot_id": s.id,
                "slot_name": s.name,
                "slot_code": s.code,
                "group_id": s.group_id,
                "avg": round(st["sum"] / st["weight"], 1) if st["weight"] > 0 else None,
                "min": round(st["min"], 1) if st["min"] is not None else None,
                "max": round(st["max"], 1) if st["max"] is not None else None,
                "out_of_range_min": oor_min,
                "alert_count": alerts_by_slot.get(s.id, 0),
                "completeness_pct": completeness,
            }
        )

    day_list = []
    all_sum = 0.0
    all_weight = 0
    all_min = None
    all_max = None
    for idx in range(num_days):
        dt_day = start_local + timedelta(days=idx)
        d_key = dt_day.date()
        ds = day_stats.get(d_key)
        if ds and ds["weight"] > 0:
            d_avg = round(ds["sum"] / ds["weight"], 1)
            d_min = round(ds["min"], 1) if ds["min"] is not None else d_avg
            d_max = round(ds["max"], 1) if ds["max"] is not None else d_avg
            all_sum += ds["sum"]
            all_weight += ds["weight"]
            all_min = d_min if all_min is None else min(all_min, d_min)
            all_max = d_max if all_max is None else max(all_max, d_max)
        else:
            d_avg = d_min = d_max = None
        day_list.append(
            {
                "label": _format_jalali_short(dt_day),
                "min": d_min,
                "avg": d_avg,
                "max": d_max,
                "alerts": alerts_by_day.get(d_key, 0),
            }
        )

    return Response(
        {
            "span_label": span_label,
            "start_iso": start_local.isoformat(),
            "threshold_value": threshold_line,
            "kpis": {
                "avg": round(all_sum / all_weight, 1) if all_weight > 0 else None,
                "min": round(all_min, 1) if all_min is not None else None,
                "max": round(all_max, 1) if all_max is not None else None,
                "alerts": len(alert_rows),
            },
            "days": day_list,
            "slots": slot_rows_out,
        }
    )
