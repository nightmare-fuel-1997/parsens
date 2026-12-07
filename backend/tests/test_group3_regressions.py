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
def test_platform_staff_unenrolled_login_returns_mfa_required_enrolled_false(api_client, user_factory):
    user_factory(
        username="unenrolled_staff",
        password="StaffPass!23",
        is_platform_staff=True,
        staff_role="support",
    )
    res = api_client.post(
        "/api/v1/auth/login/",
        {"identifier": "unenrolled_staff", "password": "StaffPass!23"},
        format="json",
    )
    assert res.status_code == 403
    body = res.json()
    assert body["error"] == "mfa_required"
    assert body["enrolled"] is False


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
