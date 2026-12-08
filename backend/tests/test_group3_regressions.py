"""Regression tests for Group 1-3 security, alerting engine, and telemetry summary fixes."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.alerts.models import AlertInstance, AlertSubscription, SlotThreshold
from apps.alerts.services.breach import evaluate_threshold_breaches
from apps.alerts.services.subscriptions import resolve_recipients_for_alert
from apps.alerts.services.sweeps import run_escalation_sweep
from apps.alerts.services.thresholds import refresh_slot_threshold_cache
from apps.alerts.services.velocity import evaluate_velocity_for_metrics
from apps.devices.models import SensorGroup, SensorSlot
from apps.telemetry.consumers import drain_realtime_stream, ingest_stream_entries
from apps.telemetry.models import SensorTelemetry
from parsense.subscriber.dlq import DLQ_STREAM
from tests.conftest import InMemoryRedis, auth_headers_for


@pytest.mark.django_db
def test_platform_staff_optional_totp_lifecycle(api_client, user_factory):
    import pyotp

    user_factory(
        username="optional_mfa_staff",
        password="StaffPass!23",
        is_platform_staff=True,
        staff_role="support",
    )
    # 1. Unenrolled staff can log in with password only (TOTP is optional)
    res_direct = api_client.post(
        "/api/v1/auth/login/",
        {"identifier": "optional_mfa_staff", "password": "StaffPass!23"},
        format="json",
    )
    assert res_direct.status_code == 200
    assert res_direct.json()["user"]["mfa_enabled"] is False
    h = {"HTTP_AUTHORIZATION": f"Bearer {res_direct.json()['access_token']}"}

    # 2. Staff enables optional TOTP from console
    setup = api_client.post("/api/v1/auth/mfa/setup/", {}, **h, format="json")
    assert setup.status_code == 200
    secret = setup.json()["secret"]
    conf = api_client.post(
        "/api/v1/auth/mfa/confirm/",
        {"code": pyotp.TOTP(secret).now()},
        **h,
        format="json",
    )
    assert conf.status_code == 200

    # 3. Once enabled, password-only login requires TOTP (403 enrolled=True)
    res_mfa = api_client.post(
        "/api/v1/auth/login/",
        {"identifier": "optional_mfa_staff", "password": "StaffPass!23"},
        format="json",
    )
    assert res_mfa.status_code == 403
    assert res_mfa.json()["error"] == "mfa_required"
    assert res_mfa.json()["enrolled"] is True

    # 4. Disabling TOTP restores password-only login
    dis = api_client.post(
        "/api/v1/auth/mfa/disable/",
        {"password": "StaffPass!23", "code": pyotp.TOTP(secret).now()},
        **h,
        format="json",
    )
    assert dis.status_code == 200
    res_after = api_client.post(
        "/api/v1/auth/login/",
        {"identifier": "optional_mfa_staff", "password": "StaffPass!23"},
        format="json",
    )
    assert res_after.status_code == 200
    assert res_after.json()["user"]["mfa_enabled"] is False


@pytest.mark.django_db
def test_threshold_and_profile_validation_rejects_invalid_bounds(api_client, org_factory, user_factory):
    org = org_factory("Val Org")
    owner = user_factory(org=org, role="owner", username="val_owner")
    slot = SensorSlot.objects.create(org=org, name="Room V")
    h = auth_headers_for(owner, org=org, roles=["owner"])

    bad_post = api_client.post(
        "/api/v1/thresholds/",
        {"slot_id": slot.id, "metric_code": "temp", "min_value": 10.0, "max_value": 10.0},
        **h,
        format="json",
    )
    assert bad_post.status_code == 400

    good_post = api_client.post(
        "/api/v1/thresholds/",
        {"slot_id": slot.id, "metric_code": "temp", "min_value": 2.0, "max_value": 8.0},
        **h,
        format="json",
    )
    assert good_post.status_code == 201
    rid = good_post.json()["id"]

    bad_patch = api_client.patch(
        f"/api/v1/thresholds/{rid}/",
        {"min_value": 9.5},
        **h,
        format="json",
    )
    assert bad_patch.status_code == 400

    bad_prof = api_client.post(
        "/api/v1/threshold-profiles/",
        {"name": "   ", "rules": {"unknown_metric": {"min_value": 1}}},
        **h,
        format="json",
    )
    assert bad_prof.status_code == 400


@pytest.mark.django_db
def test_velocity_ramp_drop_and_no_infinite_refire_after_resolve(api_client, org_factory, user_factory, redis_mock):
    org = org_factory("Vel Org")
    owner = user_factory(org=org, role="owner", username="vel_owner")
    slot = SensorSlot.objects.create(org=org, name="Ramp Bay")
    h = auth_headers_for(owner, org=org, roles=["owner"])
    t0 = 1763990000

    # Rapid 1.5C/12s ramp reaches +6.0C in 48s (>= 5.0 default) and enters grace
    for i, temp in enumerate([24.0, 25.5, 27.0, 28.5, 30.0]):
        res = evaluate_velocity_for_metrics(
            org_id=str(org.org_id),
            slot_id=slot.id,
            metrics={"temp": temp},
            ts=t0 + i * 12,
            redis_client=redis_mock,
        )
        assert res["fired"] == []

    # Stay at plateau past 55s -> fires VELOCITY_SPIKE once
    res_fire = evaluate_velocity_for_metrics(
        org_id=str(org.org_id),
        slot_id=slot.id,
        metrics={"temp": 30.2},
        ts=t0 + 110,
        redis_client=redis_mock,
    )
    assert res_fire["fired"] == ["temp"]
    alert = AlertInstance.objects.get(org=org, slot=slot, alert_type="VELOCITY_SPIKE")

    # Manual resolve while temperature remains steady at 30.2 must NOT re-fire
    res_manual = api_client.post(f"/api/v1/alerts/{alert.alert_id}/resolve/", {}, **h, format="json")
    assert res_manual.status_code == 200
    assert redis_mock.get(f"alert:paused:{alert.alert_id}") is None

    after_1 = evaluate_velocity_for_metrics(
        org_id=str(org.org_id),
        slot_id=slot.id,
        metrics={"temp": 30.2},
        ts=t0 + 125,
        redis_client=redis_mock,
    )
    after_2 = evaluate_velocity_for_metrics(
        org_id=str(org.org_id),
        slot_id=slot.id,
        metrics={"temp": 30.2},
        ts=t0 + 190,
        redis_client=redis_mock,
    )
    assert after_1["fired"] == [] and after_2["fired"] == []
    assert AlertInstance.objects.filter(org=org, slot=slot, alert_type="VELOCITY_SPIKE").exclude(status="RESOLVED").count() == 0

    # Downward rapid drop produces threshold_value below baseline (< 30.2)
    drop_start = evaluate_velocity_for_metrics(
        org_id=str(org.org_id),
        slot_id=slot.id,
        metrics={"temp": 22.0},
        ts=t0 + 200,
        redis_client=redis_mock,
    )
    assert drop_start["fired"] == []
    drop_fire = evaluate_velocity_for_metrics(
        org_id=str(org.org_id),
        slot_id=slot.id,
        metrics={"temp": 21.5},
        ts=t0 + 265,
        redis_client=redis_mock,
    )
    assert drop_fire["fired"] == ["temp"]
    drop_alert = (
        AlertInstance.objects.filter(org=org, slot=slot, alert_type="VELOCITY_SPIKE")
        .exclude(status="RESOLVED")
        .latest("triggered_at")
    )
    assert drop_alert.threshold_value < 30.2


@pytest.mark.django_db
def test_breach_high_to_low_jump_resolves_high_immediately(org_factory, redis_mock):
    org = org_factory("Jump Org")
    slot = SensorSlot.objects.create(org=org, name="Dual Zone")
    SlotThreshold.objects.create(
        org=org,
        slot=slot,
        metric_code="temp",
        min_value=2.0,
        max_value=8.0,
        breach_duration_sec=30,
        hysteresis=1.0,
        is_enabled=True,
    )
    refresh_slot_threshold_cache(slot.id, str(org.org_id), redis_client=redis_mock)

    t0 = 1763992000
    evaluate_threshold_breaches(org_id=str(org.org_id), slot_id=slot.id, metrics={"temp": 10.0}, ts=t0, redis_client=redis_mock)
    evaluate_threshold_breaches(org_id=str(org.org_id), slot_id=slot.id, metrics={"temp": 10.2}, ts=t0 + 40, redis_client=redis_mock)
    assert AlertInstance.objects.filter(org=org, slot=slot, alert_type="THRESHOLD_HIGH", status="ACTIVE_TIER_1").count() == 1

    # Direct jump below min resolves THRESHOLD_HIGH right away without leaving it open
    evaluate_threshold_breaches(org_id=str(org.org_id), slot_id=slot.id, metrics={"temp": 0.5}, ts=t0 + 60, redis_client=redis_mock)
    assert AlertInstance.objects.filter(org=org, slot=slot, alert_type="THRESHOLD_HIGH", status="RESOLVED").count() == 1


@pytest.mark.django_db
def test_subscription_opt_out_and_escalation_resume(org_factory, user_factory, redis_mock):
    org = org_factory("Sub Org")
    owner = user_factory(org=org, role="owner", username="sub_owner")
    op = user_factory(org=org, role="operator", username="sub_op")
    slot = SensorSlot.objects.create(org=org, name="Cryo 1")

    AlertSubscription.objects.create(org=org, user=op, slot=None, group=None, min_severity="WARNING", is_enabled=True)
    AlertSubscription.objects.create(org=org, user=op, slot=slot, group=None, min_severity="WARNING", is_enabled=False)

    rec = resolve_recipients_for_alert(str(org.org_id), slot.id, severity="CRITICAL", tier=1)
    rec_ids = {r["user_id"] for r in rec}
    assert owner.id in rec_ids
    assert op.id not in rec_ids

    # Unpaused ACKNOWLEDGED alert before tier3 resumes to ACTIVE_TIER_2 instead of getting stuck
    alert = AlertInstance.objects.create(
        org=org,
        slot=slot,
        alert_type="THRESHOLD_HIGH",
        metric_code="temp",
        severity="CRITICAL",
        status="ACKNOWLEDGED",
        message="high",
    )
    now = timezone.now()
    AlertInstance.objects.filter(pk=alert.pk).update(triggered_at=now - timedelta(minutes=20))
    run_escalation_sweep(now=now, redis_client=redis_mock)
    alert.refresh_from_db()
    assert alert.status == "ACTIVE_TIER_2"


@pytest.mark.django_db
def test_batch_summary_and_report_summary_endpoints(api_client, org_factory, user_factory, redis_mock):
    org = org_factory("Summary Org")
    owner = user_factory(org=org, role="owner", username="sum_owner")
    grp = SensorGroup.objects.create(org=org, name="Zone A")
    slot = SensorSlot.objects.create(
        org=org,
        group=grp,
        name="Bay 1",
        provisioning_status="PROVISIONED",
    )
    h = auth_headers_for(owner, org=org, roles=["owner"])
    base_ts = int(timezone.now().timestamp()) - 120
    ingest_stream_entries(
        [
            ("1-0", {"org_id": str(org.org_id), "slot_id": slot.id, "unit_id": "U1", "ts": base_ts, "m": {"temp": 4.5, "humidity": 52.0}, "err": []}),
            ("2-0", {"org_id": str(org.org_id), "slot_id": slot.id, "unit_id": "U1", "ts": base_ts + 60, "m": {"temp": 5.5, "humidity": 54.0}, "err": []}),
        ],
        redis_client=redis_mock,
    )

    sum_res = api_client.get("/api/v1/slots/telemetry/summary/?limit=10", **h)
    assert sum_res.status_code == 200
    entry = sum_res.json()["items"][str(slot.id)]
    assert entry["latest"]["metrics"]["temp"] in (4.5, 5.5)
    assert len(entry["series"]) == 2

    rep_res = api_client.get(f"/api/v1/telemetry/report-summary/?preset=7d&metric=temp&group_id={grp.id}", **h)
    assert rep_res.status_code == 200
    rep = rep_res.json()
    assert rep["kpis"]["min"] == 4.5 and rep["kpis"]["max"] == 5.5
    assert len(rep["days"]) == 7
    assert len(rep["slots"]) == 1


@pytest.mark.django_db
def test_consumer_integrity_fallback_dlq_and_drain_reclaim(org_factory):
    org = org_factory("Consumer Fallback Org")
    slot = SensorSlot.objects.create(org=org, name="Consumer Bay", provisioning_status="PROVISIONED")
    base_ts = int(timezone.now().timestamp())

    class _ReclaimRedis(InMemoryRedis):
        def __init__(self):
            super().__init__()
            self._drained_once = False

        def xpending_range(self, stream, group, min="-", max="+", count=100):
            return [{"message_id": "1-0", "times_delivered": 5}]

        def xrange(self, stream, min="-", max="+", count=None):
            return [("1-0", {"org_id": str(org.org_id), "slot_id": "bad"})]

        def xautoclaim(self, stream, group, consumer, min_idle_time=60000, start_id="0-0", count=100):
            if self._drained_once:
                return ("0-0", [])
            self._drained_once = True
            return (
                "0-0",
                [
                    (
                        "2-0",
                        {
                            "org_id": str(org.org_id),
                            "slot_id": str(slot.id),
                            "unit_id": "U-REC",
                            "ts": str(base_ts),
                            "m": '{"temp": 21.5}',
                            "err": "[]",
                        },
                    )
                ],
            )

        def xreadgroup(self, group, consumer, streams, count=100, block=0):
            return []

    r = _ReclaimRedis()
    # Trigger per-row IntegrityError fallback (slot 99999999 violates FK; valid row persists)
    res_mixed = ingest_stream_entries(
        [
            ("10-0", {"org_id": str(org.org_id), "slot_id": slot.id, "unit_id": "U-OK", "ts": base_ts - 10, "m": {"temp": 20.5}, "err": []}),
            ("11-0", {"org_id": str(org.org_id), "slot_id": 99999999, "unit_id": "U-BAD", "ts": base_ts - 5, "m": {"temp": 20.5}, "err": []}),
        ],
        redis_client=r,
    )
    assert res_mixed["inserted"] == 1 and res_mixed["dlq"] == 1
    assert r.xlen(DLQ_STREAM) >= 1

    res_drain = drain_realtime_stream(redis_client=r, batch_size=10)
    assert res_drain["inserted"] == 1
    assert SensorTelemetry.objects.filter(org_id=org.org_id, slot_id=slot.id).count() == 2


@pytest.mark.django_db
def test_platform_audit_logs_and_support_sessions_and_mfa_disable(api_client, org_factory, user_factory):
    import pyotp

    org = org_factory("Platform Ops Org")
    owner = user_factory(org=org, role="owner", username="po_owner")
    staff = user_factory(
        username="po_staff",
        password="StaffPass!23",
        is_platform_staff=True,
        staff_role="admin",
    )
    owner_h = auth_headers_for(owner, org=org, roles=["owner"])
    staff_h = auth_headers_for(staff, roles=[], extra_claims={"is_platform_staff": True})

    # Non-staff blocked on platform audit logs & missing session returns 404
    assert api_client.get("/api/v1/platform/audit-logs/", **owner_h).status_code == 403
    assert api_client.delete("/api/v1/auth/sessions/999999/", **owner_h).status_code == 404

    from apps.auditing.models import PlatformAuditLog

    for details in (
        {"org_name": "Org X", "hardware_id": "HW-1", "incident_id": "INC-1", "reason": "check"},
        {"name": "Unit Alpha"},
        {},
    ):
        PlatformAuditLog.objects.create(
            actor=staff,
            action="PLATFORM_ORG_UPDATED",
            target_type="organization",
            target_id=str(org.org_id),
            details=details,
        )

    logs_res = api_client.get("/api/v1/platform/audit-logs/", **staff_h)
    assert logs_res.status_code == 200
    assert len(logs_res.json()) >= 3

    sess_res = api_client.get("/api/v1/platform/support/sessions/", **staff_h)
    assert sess_res.status_code == 200

    # Enroll, confirm, then disable staff MFA via endpoint
    setup = api_client.post(
        "/api/v1/auth/mfa/setup/",
        {"username": "po_staff", "password": "StaffPass!23"},
        format="json",
    )
    assert setup.status_code == 200
    code = pyotp.TOTP(setup.json()["secret"]).now()
    conf = api_client.post(
        "/api/v1/auth/mfa/confirm/",
        {"username": "po_staff", "password": "StaffPass!23", "code": code},
        format="json",
    )
    assert conf.status_code == 200

    # Authenticated MFA reset or disable without re-auth (password + live code) is rejected (403)
    assert api_client.post("/api/v1/auth/mfa/setup/", {}, **staff_h, format="json").status_code == 403
    assert api_client.post("/api/v1/auth/mfa/disable/", {}, **staff_h, format="json").status_code == 403

    dis = api_client.post(
        "/api/v1/auth/mfa/disable/",
        {"password": "StaffPass!23", "code": pyotp.TOTP(setup.json()["secret"]).now()},
        **staff_h,
        format="json",
    )
    assert dis.status_code == 200
    assert dis.json()["mfa_enabled"] is False

    # Post-disable login requires fresh enrollment (enrolled: False)
    blocked = api_client.post(
        "/api/v1/auth/login/",
        {"identifier": "po_staff", "password": "StaffPass!23"},
        format="json",
    )
    assert blocked.status_code == 403
    assert blocked.json()["enrolled"] is False


@pytest.mark.django_db
def test_alerts_and_monitoring_celery_tasks_and_rebuild_state(org_factory, redis_mock):
    from apps.alerts.models import SlotThreshold
    from apps.alerts.services.rebuild_state import rebuild_alert_runtime_state
    from apps.alerts.tasks import (
        cache_daily_thresholds,
        dispatch_notification,
        escalate_alerts,
        los_watchdog_sweep,
        rebuild_active_state_from_db,
    )
    from apps.monitoring.tasks import (
        beat_heartbeat,
        build_alert_stats,
        build_metric_daily,
        build_metric_hourly,
        build_org_usage,
        build_slot_uptime,
    )

    org = org_factory("DR Task Org")
    slot = SensorSlot.objects.create(org=org, name="DR Room", provisioning_status="PROVISIONED")
    SlotThreshold.objects.create(org=org, slot=slot, metric_code="temp", min_value=2.0, max_value=8.0, is_enabled=True)
    ack_alert = AlertInstance.objects.create(
        org=org,
        slot=slot,
        alert_type="THRESHOLD_HIGH",
        metric_code="temp",
        severity="CRITICAL",
        status="ACKNOWLEDGED",
        acknowledged_at=timezone.now() - timedelta(minutes=2),
        message="Acked before restart",
    )

    rebuilt = rebuild_alert_runtime_state(redis_client=redis_mock)
    assert rebuilt["threshold_slots_cached"] >= 1
    assert rebuilt["acknowledged_paused_restored"] == 1
    assert redis_mock.get(f"alert:paused:{ack_alert.alert_id}") == "1"

    assert rebuild_active_state_from_db()["threshold_slots_cached"] >= 1
    assert "slots_cached" in cache_daily_thresholds()
    assert "escalated_tier2" in escalate_alerts()
    assert "checked" in los_watchdog_sweep()
    assert dispatch_notification({"event": "TEST", "recipients": []})["dispatched"] is True

    assert beat_heartbeat() == {"ok": True}
    assert "written" in build_metric_hourly()
    assert "written" in build_metric_daily()
    assert "written" in build_alert_stats()
    assert "written" in build_slot_uptime()
    assert "written" in build_org_usage()


@pytest.mark.django_db
def test_system_config_cache_and_monitoring_middlewares_and_error_reporting(org_factory, user_factory):
    import asyncio
    from unittest.mock import MagicMock, patch
    from django.http import HttpResponse
    from django.test import RequestFactory
    from apps.monitoring import error_reporting as er
    from apps.monitoring.middleware import ErrorReportingMiddleware, WebSocketErrorReportingMiddleware
    from apps.system_config.models import SystemConfiguration
    from apps.system_config.services import get_config_float, get_config_int, invalidate_config_cache

    invalidate_config_cache("test_int_cfg")
    invalidate_config_cache("test_bad_cfg")
    SystemConfiguration.objects.update_or_create(key="test_int_cfg", defaults={"value": "42"})
    SystemConfiguration.objects.update_or_create(key="test_bad_cfg", defaults={"value": "not-a-num"})
    assert get_config_int("test_int_cfg", 10) == 42
    assert get_config_int("test_int_cfg", 10, minimum=50) == 50
    assert get_config_int("test_int_cfg", 10, maximum=20) == 20
    assert get_config_int("test_bad_cfg", 10) == 10
    assert get_config_float("test_int_cfg", 1.5) == 42.0
    assert get_config_float("test_int_cfg", 1.5, minimum=50.0) == 50.0
    assert get_config_float("test_int_cfg", 1.5, maximum=20.0) == 20.0
    assert get_config_float("test_bad_cfg", 1.5) == 1.5

    rf = RequestFactory()
    org = org_factory("MW Org")
    user = user_factory(org=org, role="owner", username="mw_owner")

    req_500 = rf.post("/api/v1/slots/?token=secret", data='{"password":"p","ok":1}', content_type="application/json")
    req_500.user = user
    req_500.jwt_claims = {"org_id": str(org.org_id), "roles": ["owner"]}
    mw = ErrorReportingMiddleware(lambda _r: HttpResponse("fail", status=500))
    resp = mw(req_500)
    assert resp.status_code == 500
    assert "X-Request-ID" in resp

    ctx = er.build_http_context(req_500)
    assert ctx["body"]["password"] == "[REDACTED]"

    try:
        raise RuntimeError("mw boom")
    except RuntimeError as exc:
        assert mw.process_exception(req_500, exc) is None

    async def _http_inner(scope, receive, send):
        return "http-ok"

    async def _ws_boom(scope, receive, send):
        raise ValueError("ws boom")

    ws_mw_http = WebSocketErrorReportingMiddleware(_http_inner)
    assert asyncio.run(ws_mw_http({"type": "http"}, None, None)) == "http-ok"
    ws_mw_err = WebSocketErrorReportingMiddleware(_ws_boom)
    with pytest.raises(ValueError):
        asyncio.run(ws_mw_err({"type": "websocket", "path": "/ws/slots/1/", "client": ("127.0.0.1", 1234)}, None, None))

    res_disabled = er.report_message("Test Alert", "Body detail", source="ops", sync=True)
    assert res_disabled["sent"] is False

    cfg = er.ErrorReportingConfig(
        enabled=True,
        bot_token="123456:ABC-test-token",
        chat_id="-100123",
        thread_id=None,
        api_base_url="https://api.telegram.org",
        proxy_url="",
        dedup_sec=60,
        max_per_min=20,
        timeout_sec=1.0,
        env="test",
        service="daphne",
        release="v1",
    )
    fake_resp = MagicMock()
    fake_resp.status = 200
    fake_resp.read.return_value = b'{"ok": true}'
    fake_ctx = MagicMock()
    fake_ctx.__enter__.return_value = fake_resp
    fake_ctx.__exit__.return_value = False
    with patch("urllib.request.urlopen", return_value=fake_ctx):
        res_sent = er.report_message("Test Alert", "Body detail", source="ops", sync=True, cfg=cfg)
        assert res_sent["sent"] is True
        res_dup = er.report_message("Test Alert", "Body detail", source="ops", sync=True, cfg=cfg)
        assert res_dup["sent"] is False
