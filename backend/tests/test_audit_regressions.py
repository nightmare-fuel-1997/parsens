"""Regression tests covering Batch 1-3 security, alerting, MQTT, scale, and config fixes."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone as dt_timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.utils import timezone

from apps.accounts.models import AccountRoleScope, OrgMember, UserSession, normalize_phone_number
from apps.alerts.models import AlertInstance, MaintenanceMute, SlotThreshold
from apps.alerts.services.breach import evaluate_threshold_breaches
from apps.alerts.services.redis_keys import breach_state_key, velocity_grace_key
from apps.alerts.services.subscriptions import resolve_recipients_for_alert
from apps.alerts.services.sweeps import run_escalation_sweep, run_los_watchdog_sweep
from apps.alerts.services.velocity import evaluate_velocity_for_metrics
from apps.auditing.models import AccountActivityLog
from apps.devices.models import DeviceUnit, SensorGroup, SensorSlot
from apps.monitoring.error_reporting import format_telegram_html, sanitize_text, sanitize_value
from apps.monitoring.metrics import K_INGESTED, bump_ingested
from apps.monitoring.services_aggregates import build_metric_hourly_for_window
from apps.telemetry.models import MetricHourlyAggregate, SensorTelemetry
from parsense.subscriber.dlq import DLQ_STREAM
from parsense.subscriber.main import handle_message
from tests.conftest import auth_headers_for


@pytest.mark.django_db
def test_legacy_login_removed_and_phone_normalized(api_client):
    res = api_client.post(
        "/api/v1/login/",
        {"identifier": "09123456789", "password": "wrong"},
        format="json",
    )
    assert res.status_code == 404
    assert normalize_phone_number("09123456789") == "+989123456789"
    assert normalize_phone_number("۰۹۱۲۳۴۵۶۷۸۹") == "+989123456789"


@pytest.mark.django_db
def test_scoped_user_isolation_slots_groups_mutes_audit_reconciliation(
    api_client, org_factory, user_factory
):
    org = org_factory("Scope Iso Org")
    owner = user_factory(org=org, role="owner", username="iso_owner")
    op = user_factory(org=org, role="operator", username="iso_op")
    grp1 = SensorGroup.objects.create(org=org, name="Zone 1")
    grp2 = SensorGroup.objects.create(org=org, name="Zone 2")
    slot1 = SensorSlot.objects.create(
        org=org, group=grp1, name="Slot 1", provisioning_status="PROVISIONED"
    )
    slot2 = SensorSlot.objects.create(
        org=org, group=grp2, name="Slot 2", provisioning_status="PROVISIONED"
    )

    AccountRoleScope.objects.create(org=org, user=op, group=grp1, role="operator")
    now = timezone.now()
    MaintenanceMute.objects.create(
        org=org,
        group=grp1,
        starts_at=now - timedelta(minutes=5),
        ends_at=now + timedelta(hours=1),
        reason="z1",
        created_by=owner,
    )
    MaintenanceMute.objects.create(
        org=org,
        group=grp2,
        starts_at=now - timedelta(minutes=5),
        ends_at=now + timedelta(hours=1),
        reason="z2",
        created_by=owner,
    )
    AccountActivityLog.objects.create(org=org, actor=owner, action="A1", group=grp1, slot=slot1)
    AccountActivityLog.objects.create(org=org, actor=owner, action="A2", group=grp2, slot=slot2)

    h = auth_headers_for(op, org=org, roles=["operator"])

    slots_res = api_client.get("/api/v1/slots/", **h)
    assert slots_res.status_code == 200
    assert {s["id"] for s in slots_res.json()} == {slot1.id}

    groups_res = api_client.get("/api/v1/groups/", **h)
    assert groups_res.status_code == 200
    assert {g["id"] for g in groups_res.json()} == {grp1.id}

    mutes_res = api_client.get("/api/v1/mutes/", **h)
    assert mutes_res.status_code == 200
    assert {m["reason"] for m in mutes_res.json()} == {"z1"}

    logs_res = api_client.get("/api/v1/audit-logs/", **h)
    assert logs_res.status_code == 200
    logs_payload = logs_res.json()
    log_items = logs_payload["results"] if isinstance(logs_payload, dict) else logs_payload
    assert {item["action"] for item in log_items} == {"A1"}

    recon_res = api_client.get("/api/v1/reconciliation/", **h)
    assert recon_res.status_code == 200
    assert recon_res.json()["provisioned_slots"] == 1

    owner_recon = api_client.get(
        "/api/v1/reconciliation/", **auth_headers_for(owner, org=org, roles=["owner"])
    )
    assert owner_recon.status_code == 200
    assert owner_recon.json()["provisioned_slots"] == 2


@pytest.mark.django_db
def test_member_demotion_overlapping_scopes_and_switch_org_revoked_session(
    api_client, org_factory, user_factory
):
    org1 = org_factory("Org One")
    org2 = org_factory("Org Two")
    owner = user_factory(org=org1, role="owner", username="dem_owner")
    member_user = user_factory(org=org1, role="operator", username="dem_op")
    OrgMember.objects.create(org=org2, user=member_user, role="operator", is_active=True)

    grp = SensorGroup.objects.create(org=org1, name="Hall A")
    slot = SensorSlot.objects.create(org=org1, group=grp, name="Bay A1")
    AccountRoleScope.objects.create(org=org1, user=member_user, group=grp, role="operator")
    AccountRoleScope.objects.create(org=org1, user=member_user, slot=slot, role="operator")
    member_obj = OrgMember.objects.get(org=org1, user=member_user)

    owner_h = auth_headers_for(owner, org=org1, roles=["owner"])
    demote_res = api_client.patch(
        f"/api/v1/org/members/{member_obj.id}/",
        {"role": "viewer"},
        **owner_h,
        format="json",
    )
    assert demote_res.status_code == 200
    roles_left = set(
        AccountRoleScope.objects.filter(org=org1, user=member_user).values_list("role", flat=True)
    )
    assert roles_left == {"viewer"}

    sess = UserSession.objects.create(
        user=member_user,
        refresh_jti="revoked-jti-test-1",
        revoked_at=timezone.now(),
    )
    revoked_h = auth_headers_for(
        member_user,
        org=org1,
        roles=["operator"],
        extra_claims={"sid": sess.refresh_jti},
    )
    sw_res = api_client.post(
        "/api/v1/auth/switch-org/",
        {"org_id": str(org2.org_id)},
        **revoked_h,
        format="json",
    )
    assert sw_res.status_code == 401


def test_telegram_redaction_and_html_truncation():
    raw_txt = "Authorization: Bearer super_secret_jwt_123 postgres://user:pass123@db:5432/parsense"
    cleaned = sanitize_text(raw_txt)
    assert "super_secret_jwt_123" not in cleaned
    assert "pass123" not in cleaned

    scrubbed = sanitize_value(
        {
            "otp_code": "123456",
            "phone_number": "+989121112233",
            "email": "user@example.com",
            "nested": {"token": "abc"},
            "safe": "ok",
        }
    )
    assert scrubbed["otp_code"] == "[REDACTED]"
    assert scrubbed["phone_number"] == "[REDACTED]"
    assert scrubbed["email"] == "[REDACTED]"
    assert scrubbed["nested"]["token"] == "[REDACTED]"
    assert scrubbed["safe"] == "ok"

    huge_tb = "Traceback (most recent call last):\n" + ("  File 'app.py', line 10\n" * 400)
    html_out = format_telegram_html(
        {
            "severity": "ERROR",
            "source": "backend",
            "service": "daphne",
            "env": "production",
            "release": "v1",
            "error_type": "ValueError",
            "error_message": "boom",
            "location": "app.py:10",
            "fingerprint": "fp123",
            "time_tehran": "1405-09-17 12:00:00 +0330",
            "traceback": huge_tb,
        }
    )
    assert len(html_out) <= 4096
    assert html_out.count("<pre>") == html_out.count("</pre>")


@pytest.mark.django_db
def test_subscriber_poison_control_payload_sent_to_dlq(redis_mock):
    msg = SimpleNamespace(topic="d/SN-POISON-1/rep", payload=b'{"cfg_v": 2}')
    with patch(
        "parsense.subscriber.diagnostics.dispatch_reported_message",
        side_effect=ValueError("bad cfg payload"),
    ):
        outcome = handle_message(msg, redis_client=redis_mock)

    assert outcome == "DLQ"
    assert redis_mock.xlen(DLQ_STREAM) == 1


@pytest.mark.django_db
def test_velocity_orphan_grace_gap_reset_and_breach_out_of_order(org_factory, redis_mock):
    org = org_factory("Alert Guard Org")
    slot = SensorSlot.objects.create(org=org, name="Guard Room")
    t0 = 1764000000

    # Orphan grace key without baseline must be purged instead of comparing stale peak
    grace_key = velocity_grace_key(slot.id, "temp")
    redis_mock.set(grace_key, '{"started_ts": 1763999900, "baseline": 20.0}', ex=300)
    evaluate_velocity_for_metrics(
        org_id=str(org.org_id),
        slot_id=slot.id,
        metrics={"temp": 24.0},
        ts=t0,
        redis_client=redis_mock,
    )
    assert redis_mock.get(grace_key) is None

    # Gap > VELOCITY_WINDOW_SEC (75s) resets baseline instead of firing slow drift as spike
    res_gap = evaluate_velocity_for_metrics(
        org_id=str(org.org_id),
        slot_id=slot.id,
        metrics={"temp": 31.0},
        ts=t0 + 100,
        redis_client=redis_mock,
    )
    assert res_gap["fired"] == []

    # Out-of-order older breach sample must not reset ongoing breach state
    SlotThreshold.objects.create(
        org=org,
        slot=slot,
        metric_code="temp",
        min_value=10.0,
        max_value=25.0,
        breach_duration_sec=120,
        hysteresis=1.0,
        is_enabled=True,
    )
    evaluate_threshold_breaches(
        org_id=str(org.org_id),
        slot_id=slot.id,
        metrics={"temp": 28.0},
        ts=t0 + 50,
        redis_client=redis_mock,
    )
    bkey = breach_state_key(slot.id, "temp")
    assert redis_mock.get(bkey) is not None

    evaluate_threshold_breaches(
        org_id=str(org.org_id),
        slot_id=slot.id,
        metrics={"temp": 18.0},
        ts=t0 + 10,
        redis_client=redis_mock,
    )
    assert redis_mock.get(bkey) is not None


@pytest.mark.django_db
def test_escalation_no_downgrade_and_los_respects_report_interval(org_factory, redis_mock):
    org = org_factory("Sweep Guard Org")
    now = timezone.now()
    unit = DeviceUnit.objects.create(
        unit_id="SN-LOS-INT",
        hardware_id="hw:los:int",
        state="BOUND",
        bound_at=now - timedelta(minutes=10),
    )
    slot = SensorSlot.objects.create(
        org=org,
        name="Long Interval Bay",
        provisioning_status="PROVISIONED",
        active_unit=unit,
        report_interval_sec=120,
    )

    alert = AlertInstance.objects.create(
        org=org,
        slot=slot,
        alert_type="THRESHOLD_HIGH",
        metric_code="temp",
        severity="CRITICAL",
        status="ACKNOWLEDGED",
        triggered_at=now - timedelta(hours=2),
        escalated_tier2_at=now - timedelta(hours=1),
        escalated_tier3_at=now - timedelta(minutes=20),
        message="Tier 3 paused then unpaused",
    )
    run_escalation_sweep(now=now, redis_client=redis_mock)
    alert.refresh_from_db()
    assert alert.status == "ACTIVE_TIER_3"

    base_ts = int(now.timestamp())
    redis_mock.set(f"slot:last_seen:{slot.id}", str(base_ts))
    los_early = run_los_watchdog_sweep(now_ts=base_ts + 250, redis_client=redis_mock)
    assert los_early["offline_fired"] == 0

    los_late = run_los_watchdog_sweep(now_ts=base_ts + 370, redis_client=redis_mock)
    assert los_late["offline_fired"] == 1


@pytest.mark.django_db
def test_resolve_recipients_inactive_user_metrics_ttl_and_hourly_unknown_metric(
    org_factory, user_factory, redis_mock
):
    org = org_factory("Scale Guard Org")
    owner = user_factory(org=org, role="owner", username="scale_owner")
    inactive_op = user_factory(org=org, role="operator", username="scale_inactive")
    inactive_op.is_active = False
    inactive_op.save(update_fields=["is_active"])
    slot = SensorSlot.objects.create(org=org, name="Scale Bay")

    rec = resolve_recipients_for_alert(str(org.org_id), slot.id, severity="CRITICAL", tier=1)
    rec_ids = {r["user_id"] for r in rec}
    assert owner.id in rec_ids
    assert inactive_op.id not in rec_ids

    bump_ingested(str(org.org_id), slot.id, 3, client=redis_mock)
    assert redis_mock.ttl(K_INGESTED.format(org=org.org_id, slot=slot.id)) > 0

    bucket = datetime(2026, 12, 1, 10, 0, tzinfo=dt_timezone.utc)
    SensorTelemetry.objects.create(
        org=org,
        slot=slot,
        server_received_ts=bucket + timedelta(minutes=5),
        device_ts=bucket + timedelta(minutes=5),
        metrics={"temp": 22.5, "unknown_metric_xyz": 99.0},
    )
    written = build_metric_hourly_for_window(bucket)
    assert written == 1
    assert MetricHourlyAggregate.objects.filter(
        org_id=org.org_id, slot_id=slot.id, bucket_hr=bucket, metric_id="temp"
    ).exists()
    assert not MetricHourlyAggregate.objects.filter(
        org_id=org.org_id, slot_id=slot.id, bucket_hr=bucket, metric_id="unknown_metric_xyz"
    ).exists()
