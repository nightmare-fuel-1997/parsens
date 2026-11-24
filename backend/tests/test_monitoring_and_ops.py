"""Tests for health, time, status, metrics, audit logs, reconciliation, rollups & sessions."""

from __future__ import annotations

from datetime import datetime, timezone as dt_timezone

import pytest
from django.utils import timezone

from apps.accounts.models import AccountRoleScope, UserSession
from apps.alerts.models import AlertInstance
from apps.auditing.models import AccountActivityLog
from apps.devices.models import DeviceUnit, SensorSlot
from apps.monitoring.models import MetricDailyAggregate, OrgDailyUsage, SlotDailyUptime
from apps.monitoring.services_aggregates import (
    build_alert_stats_for_day,
    build_metric_daily_for_day,
    build_metric_hourly_for_window,
    build_org_usage_for_day,
    build_slot_uptime_for_day,
)
from apps.telemetry.models import MetricHourlyAggregate, SensorTelemetry
from tests.conftest import auth_headers_for


@pytest.mark.django_db
def test_public_health_time_status_and_prometheus_metrics(api_client):
    assert api_client.get("/api/v1/health/").status_code == 200
    t_res = api_client.get("/api/v1/hardware/time/")
    assert t_res.status_code == 200 and isinstance(t_res.json()["ts"], int)
    assert api_client.get("/api/v1/status/").json()["version"] == "1.0.0"

    m_res = api_client.get("/api/v1/metrics/")
    assert m_res.status_code == 200
    body = m_res.content.decode("utf-8")
    assert "telemetry_ingested_total" in body
    assert "alerts_created_total" in body
    assert "celery_beat_heartbeat_timestamp_seconds" in body


@pytest.mark.django_db
def test_audit_logs_reconciliation_password_change_and_sessions(api_client, org_factory, user_factory):
    org = org_factory("Ops Org")
    owner = user_factory(org=org, role="owner", username="ops_owner", password="OldPassword!123")
    operator = user_factory(org=org, role="operator", username="ops_operator")
    viewer = user_factory(org=org, role="viewer", username="ops_viewer")

    s1 = SensorSlot.objects.create(org=org, name="Allowed Ops Slot", provisioning_status="PROVISIONED")
    s2 = SensorSlot.objects.create(org=org, name="Hidden Ops Slot", provisioning_status="PROVISIONED")
    AccountRoleScope.objects.create(org=org, user=operator, role="operator", slot=s1)

    AccountActivityLog.objects.create(actor=owner, org=org, slot=s1, action="SLOT_EVENT_1")
    AccountActivityLog.objects.create(actor=owner, org=org, slot=s2, action="SLOT_EVENT_2")

    op_h = auth_headers_for(operator, org=org, roles=["operator"])
    viewer_h = auth_headers_for(viewer, org=org, roles=["viewer"])
    owner_h = auth_headers_for(owner, org=org, roles=["owner"])

    # Viewer blocked from audit-logs & reconciliation
    assert api_client.get("/api/v1/audit-logs/", **viewer_h).status_code == 403
    assert api_client.get("/api/v1/reconciliation/", **viewer_h).status_code == 403

    # Operator sees only scoped slot events
    op_logs = api_client.get("/api/v1/audit-logs/", **op_h)
    assert op_logs.status_code == 200
    assert [row["action"] for row in op_logs.json()] == ["SLOT_EVENT_1"]

    rec = api_client.get("/api/v1/reconciliation/", **owner_h)
    assert rec.status_code == 200
    assert rec.json()["provisioned_slots"] == 2

    # Password change + session listing & revocation
    sess_other = UserSession.objects.create(user=owner, refresh_jti="other-jti-123")
    pw_res = api_client.post(
        "/api/v1/auth/password/change/",
        {"old_password": "OldPassword!123", "new_password": "NewStrongPassword!456"},
        **owner_h,
        format="json",
    )
    assert pw_res.status_code == 200
    sess_other.refresh_from_db()
    assert sess_other.revoked_at is not None

    sess_list = api_client.get("/api/v1/auth/sessions/", **owner_h)
    assert sess_list.status_code == 200
    del_res = api_client.delete(f"/api/v1/auth/sessions/{sess_other.id}/", **owner_h)
    assert del_res.status_code == 200


@pytest.mark.django_db
def test_hourly_daily_rollups_uptime_and_usage_tasks(org_factory):
    org = org_factory("Rollup Org")
    unit = DeviceUnit.objects.create(unit_id="SP-R-1", hardware_id="HW-R-1", state="BOUND")
    slot = SensorSlot.objects.create(org=org, name="Rollup Slot", active_unit=unit, provisioning_status="PROVISIONED")

    anchor = datetime(2026, 5, 10, 10, 0, tzinfo=dt_timezone.utc)
    for minute in (5, 10, 15):
        ts = anchor.replace(minute=minute)
        SensorTelemetry.objects.create(
            server_received_ts=ts,
            device_ts=ts,
            org=org,
            slot=slot,
            unit_id="SP-R-1",
            metrics={"temp": 20.0 + minute * 0.1, "humidity": 50.0},
        )
    AlertInstance.objects.create(
        org=org,
        slot=slot,
        alert_type="THRESHOLD_HIGH",
        metric_code="temp",
        severity="WARNING",
        message="Warm",
        triggered_at=anchor,
    )

    assert build_metric_hourly_for_window(anchor) >= 2
    assert MetricHourlyAggregate.objects.filter(org_id=org.org_id, slot_id=slot.id).count() >= 2
    assert build_metric_daily_for_day(anchor.date()) >= 2
    assert MetricDailyAggregate.objects.filter(org=org, slot=slot, day=anchor.date()).exists()
    assert build_alert_stats_for_day(anchor.date()) == 1
    assert build_slot_uptime_for_day(anchor.date()) == 1
    assert SlotDailyUptime.objects.get(org=org, slot=slot, day=anchor.date()).received_minutes == 3
    assert build_org_usage_for_day(anchor.date()) == 1
    assert OrgDailyUsage.objects.get(org=org, day=anchor.date()).telemetry_messages == 3
