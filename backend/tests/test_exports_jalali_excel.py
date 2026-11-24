"""Tests for Jalali Asia/Tehran formatting and CSV + Excel (.xlsx) telemetry/alert exports."""

from __future__ import annotations

import io
from datetime import datetime, timezone as dt_timezone

import openpyxl
import pytest

from apps.accounts.models import AccountRoleScope
from apps.alerts.models import AlertInstance
from apps.common.jalali import format_jalali_datetime, gregorian_to_jalali
from apps.devices.models import SensorSlot
from apps.telemetry.models import SensorTelemetry
from tests.conftest import auth_headers_for


def test_gregorian_to_jalali_known_dates():
    # 2025-03-21 UTC -> 1404-01-01 Nowruz
    assert gregorian_to_jalali(2025, 3, 21) == (1404, 1, 1)
    # 2026-03-21 UTC -> 1405-01-01
    assert gregorian_to_jalali(2026, 3, 21) == (1405, 1, 1)
    # 2025-03-21 20:00 UTC -> +03:30 Tehran -> 23:30 -> still 1404/01/01
    dt = datetime(2025, 3, 21, 20, 0, 5, tzinfo=dt_timezone.utc)
    assert format_jalali_datetime(dt) == "1404/01/01 23:30:05"


@pytest.mark.django_db
def test_csv_and_xlsx_telemetry_and_alerts_exports_with_scope_enforcement(api_client, org_factory, user_factory):
    org = org_factory("Export Org")
    viewer = user_factory(org=org, role="viewer", username="exp_viewer")
    s1 = SensorSlot.objects.create(
        org=org,
        name="Slot Export 1",
        supported_metrics=["temp", "humidity", "pressure"],
    )
    s2 = SensorSlot.objects.create(org=org, name="Slot Secret 2")
    AccountRoleScope.objects.create(org=org, user=viewer, role="viewer", slot=s1)

    dt = datetime(2025, 3, 21, 10, 0, 0, tzinfo=dt_timezone.utc)
    SensorTelemetry.objects.create(
        server_received_ts=dt,
        device_ts=dt,
        org=org,
        slot=s1,
        unit_id="SP-EXP-1",
        metrics={"temp": 24.5, "humidity": 50.2, "pressure": 1012.8},
    )
    AlertInstance.objects.create(
        org=org,
        slot=s1,
        alert_type="THRESHOLD_HIGH",
        metric_code="temp",
        severity="CRITICAL",
        trigger_value=31.0,
        threshold_value=28.0,
        message="Allowed slot alert",
        triggered_at=dt,
    )
    AlertInstance.objects.create(
        org=org,
        slot=s2,
        alert_type="THRESHOLD_HIGH",
        metric_code="temp",
        severity="CRITICAL",
        trigger_value=32.0,
        threshold_value=28.0,
        message="Secret slot alert",
        triggered_at=dt,
    )

    h = auth_headers_for(viewer, org=org, roles=["viewer"])

    # CSV telemetry export
    csv_res = api_client.get(f"/api/v1/slots/{s1.id}/telemetry/export/?export_format=csv", **h)
    assert csv_res.status_code == 200
    csv_text = csv_res.content.decode("utf-8-sig")
    assert "1404/01/01 13:30:00" in csv_text
    assert "pressure_hpa" in csv_text
    assert "1012.8" in csv_text

    # Excel (.xlsx) telemetry export
    xlsx_res = api_client.get(f"/api/v1/slots/{s1.id}/telemetry/export/?export_format=xlsx", **h)
    assert xlsx_res.status_code == 200
    assert "spreadsheetml" in xlsx_res["Content-Type"]
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_res.content))
    ws = wb.active
    headers = [cell.value for cell in ws[1]]
    assert "jalali_datetime_tehran" in headers
    row1 = [cell.value for cell in ws[2]]
    assert "1404/01/01 13:30:00" in row1

    # Scoped viewer cannot export s2 telemetry (404)
    assert api_client.get(f"/api/v1/slots/{s2.id}/telemetry/export/?export_format=csv", **h).status_code == 404

    # Alerts Excel export contains only s1 alert (never s2)
    al_xlsx = api_client.get("/api/v1/alerts/export/?export_format=xlsx", **h)
    assert al_xlsx.status_code == 200
    wb_a = openpyxl.load_workbook(io.BytesIO(al_xlsx.content))
    ws_a = wb_a.active
    assert ws_a.max_row == 2
    values = [cell.value for cell in ws_a[2]]
    assert "Allowed slot alert" in values
