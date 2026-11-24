"""Tests for Smart 60s lighter-test grace, Plateau Protection, thresholds, ack, escalation & LOS."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.alerts.models import AlertInstance, MaintenanceMute, SlotThreshold
from apps.alerts.services.notifications import NotificationDispatcher, register_adapter
from apps.alerts.services.sweeps import run_escalation_sweep, run_los_watchdog_sweep
from apps.alerts.services.velocity import evaluate_velocity_for_metrics
from apps.auditing.models import AccountActivityLog
from apps.devices.models import DeviceUnit, SensorSlot
from apps.telemetry.consumers import ingest_stream_entries
from tests.conftest import auth_headers_for


@pytest.mark.django_db
def test_lighter_test_grace_suppresses_brief_spike_and_plateau_fires_emergency(org_factory, user_factory, redis_mock):
    org = org_factory("Safety Grace Org")
    owner = user_factory(org=org, role="owner")
    slot = SensorSlot.objects.create(org=org, name="Engine Room 4")

    # Even with an active maintenance mute, velocity emergency MUST NOT be silenced
    MaintenanceMute.objects.create(
        org=org,
        slot=slot,
        starts_at=timezone.now() - timedelta(minutes=5),
        ends_at=timezone.now() + timedelta(hours=1),
        reason="routine check",
        created_by=owner,
    )

    dispatched = []
    register_adapter(lambda payload: dispatched.append(payload))

    t0 = 1763980000
    # 1. Establish baseline 24.0 C
    evaluate_velocity_for_metrics(org_id=str(org.org_id), slot_id=slot.id, metrics={"temp": 24.0}, ts=t0, redis_client=redis_mock)
    # 2. Lighter spike at +20s -> opens smart 55s grace without firing
    r_spike = evaluate_velocity_for_metrics(
        org_id=str(org.org_id), slot_id=slot.id, metrics={"temp": 34.0}, ts=t0 + 20, is_live_frame=True, redis_client=redis_mock
    )
    assert r_spike["fired"] == []
    # 3. Lighter removed, returns to 24.5 C at +45s (< 55s) -> SUPPRESSED & audited!
    r_rec = evaluate_velocity_for_metrics(
        org_id=str(org.org_id), slot_id=slot.id, metrics={"temp": 24.5}, ts=t0 + 45, is_live_frame=True, redis_client=redis_mock
    )
    assert r_rec["suppressed"] == ["temp"]
    assert AccountActivityLog.objects.filter(org=org, slot=slot, action="SENSOR_LIVE_TEST_SUPPRESSED").exists()
    assert AlertInstance.objects.filter(org=org, slot=slot).count() == 0

    # 4. Real fire plateau: spike stays high past 55s -> FIRES EMERGENCY bypassing MaintenanceMute!
    evaluate_velocity_for_metrics(org_id=str(org.org_id), slot_id=slot.id, metrics={"temp": 24.5}, ts=t0 + 100, redis_client=redis_mock)
    evaluate_velocity_for_metrics(org_id=str(org.org_id), slot_id=slot.id, metrics={"temp": 35.0}, ts=t0 + 110, is_live_frame=True, redis_client=redis_mock)
    r_plat = evaluate_velocity_for_metrics(
        org_id=str(org.org_id), slot_id=slot.id, metrics={"temp": 36.0}, ts=t0 + 170, is_live_frame=False, redis_client=redis_mock
    )
    assert r_plat["fired"] == ["temp"]
    alert = AlertInstance.objects.get(org=org, slot=slot)
    assert alert.alert_type == "VELOCITY_SPIKE"
    assert alert.severity == "EMERGENCY"
    assert alert.status == "ACTIVE_TIER_1"
    assert len(dispatched) == 1


@pytest.mark.django_db
def test_threshold_breach_hysteresis_ack_escalation_and_los_watchdog(api_client, org_factory, user_factory, redis_mock):
    org = org_factory("Esc Org")
    owner = user_factory(org=org, role="owner", username="esc_owner")
    operator = user_factory(org=org, role="operator", username="esc_op")
    unit = DeviceUnit.objects.create(unit_id="SP-ESC-1", hardware_id="HW-ESC-1", state="BOUND")
    slot = SensorSlot.objects.create(
        org=org,
        name="Cold Room",
        active_unit=unit,
        provisioning_status="PROVISIONED",
    )

    op_h = auth_headers_for(operator, org=org, roles=["operator"])
    owner_h = auth_headers_for(owner, org=org, roles=["owner"])
    _ = owner_h

    # Configure threshold via API (breach_duration=60s, hysteresis=1.0)
    t_res = api_client.post(
        "/api/v1/thresholds/",
        {
            "slot_id": slot.id,
            "metric_code": "temp",
            "min_value": 2.0,
            "max_value": 8.0,
            "breach_duration_sec": 60,
            "hysteresis": 1.0,
            "severity": "CRITICAL",
        },
        **op_h,
        format="json",
    )
    assert t_res.status_code == 201

    base_ts = 1763981000
    # Feed slow drift breaches above 8.0 (small steps < velocity limit) across 70s -> THRESHOLD_HIGH
    ingest_stream_entries(
        [("1-0", {"org_id": str(org.org_id), "slot_id": slot.id, "unit_id": "SP-ESC-1", "ts": base_ts, "m": {"temp": 9.5}, "err": []})],
        redis_client=redis_mock,
    )
    ingest_stream_entries(
        [("2-0", {"org_id": str(org.org_id), "slot_id": slot.id, "unit_id": "SP-ESC-1", "ts": base_ts + 70, "m": {"temp": 9.6}, "err": []})],
        redis_client=redis_mock,
    )
    alert = AlertInstance.objects.get(org=org, slot=slot, alert_type="THRESHOLD_HIGH")

    # Test Tier 1 -> Tier 2 escalation sweep when unacknowledged > 15m
    AlertInstance.objects.filter(pk=alert.pk).update(triggered_at=timezone.now() - timedelta(minutes=18))
    esc1 = run_escalation_sweep(redis_client=redis_mock)
    assert esc1["escalated_tier2"] == 1
    alert.refresh_from_db()
    assert alert.status == "ACTIVE_TIER_2"

    # Acknowledge pauses escalation (does NOT escalate to Tier 3 while paused!)
    ack_res = api_client.post(f"/api/v1/alerts/{alert.alert_id}/acknowledge/", {"note": "checking"}, **op_h, format="json")
    assert ack_res.status_code == 200
    assert ack_res.json()["status"] == "ACKNOWLEDGED"

    # Force overdue past 35m -> pause blocks escalation while alert:paused:{id} present
    esc_paused = run_escalation_sweep(now=timezone.now() + timedelta(minutes=35), redis_client=redis_mock)
    assert esc_paused["escalated_tier3"] == 0

    # Expire pause key -> escalates cleanly to Tier 3
    redis_mock.delete(f"alert:paused:{alert.alert_id}")
    esc_t3 = run_escalation_sweep(now=timezone.now() + timedelta(minutes=35), redis_client=redis_mock)
    assert esc_t3["escalated_tier3"] == 1
    alert.refresh_from_db()
    assert alert.status == "ACTIVE_TIER_3"

    # Hysteresis recovery (temp <= 8.0 - 1.0 = 7.0) auto-resolves alert
    ingest_stream_entries(
        [("3-0", {"org_id": str(org.org_id), "slot_id": slot.id, "unit_id": "SP-ESC-1", "ts": base_ts + 130, "m": {"temp": 6.8}, "err": []})],
        redis_client=redis_mock,
    )
    alert.refresh_from_db()
    assert alert.status == "RESOLVED"

    # LOS Watchdog fires DEVICE_OFFLINE when slot:last_seen is older than 180s
    redis_mock.set(f"slot:last_seen:{slot.id}", str(base_ts))
    los = run_los_watchdog_sweep(now_ts=base_ts + 250, redis_client=redis_mock)
    assert los["offline_fired"] == 1
    assert AlertInstance.objects.filter(org=org, slot=slot, alert_type="DEVICE_OFFLINE").exclude(status="RESOLVED").exists()
    _ = (SlotThreshold, NotificationDispatcher)
