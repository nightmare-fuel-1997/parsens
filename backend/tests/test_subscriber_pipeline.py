"""Tests for parsense.subscriber pipeline (Option A+1, clock-drift, pressure auto-discovery, DLQ)."""

from __future__ import annotations

import json
import time

import pytest

from apps.auditing.models import AccountActivityLog
from apps.devices.models import DeviceUnit, SensorSlot
from apps.telemetry.consumers import drain_realtime_stream
from apps.telemetry.models import SensorTelemetry
from parsense.subscriber.dlq import DLQ_STREAM
from parsense.subscriber.main import handle_message


class _FakeMsg:
    def __init__(self, topic: str, payload: bytes | str):
        self.topic = topic
        self.payload = payload if isinstance(payload, bytes) else payload.encode("utf-8")


@pytest.mark.django_db
def test_subscriber_option_a1_clock_drift_autodiscovery_and_dlq(org_factory, redis_mock):
    org = org_factory("Pipeline Org")
    unit = DeviceUnit.objects.create(unit_id="SP-PIPE-1", hardware_id="HW-PIPE-1", state="BOUND")
    slot = SensorSlot.objects.create(
        org=org,
        name="Chamber 1",
        active_unit=unit,
        provisioning_status="PROVISIONED",
    )
    unprov_u = DeviceUnit.objects.create(unit_id="SP-UNPROV", hardware_id="HW-UNP", state="BOUND")
    SensorSlot.objects.create(
        org=org,
        name="Unprov",
        active_unit=unprov_u,
        provisioning_status="PENDING_INSTALLATION",
    )

    # Unprovisioned slot goes straight to DLQ + negative cache
    res_unp = handle_message(
        _FakeMsg(
            f"{org.org_id}/p/SP-UNPROV/t",
            json.dumps({"v": 1, "uid": "SP-UNPROV", "ts": int(time.time()), "m": {"temp": 22.0}}),
        ),
        redis_client=redis_mock,
    )
    assert res_unp == "DLQ"
    assert redis_mock.get(f"unit:neg:{org.org_id}:SP-UNPROV") == "1"
    assert redis_mock.xlen(DLQ_STREAM) == 1

    # Valid telemetry + clock drift > 600s + 3 windows of pressure triggers Auto-Discovery!
    now = int(time.time())
    for i in range(3):
        bad_ts = now - 3600 + i * 60  # severe 1-hour skew -> clamped to per-minute server_now + clock_drift=True
        res = handle_message(
            _FakeMsg(
                f"{org.org_id}/p/SP-PIPE-1/t",
                json.dumps(
                    {
                        "v": 1,
                        "uid": "SP-PIPE-1",
                        "ts": bad_ts,
                        "m": {"temp": 24.5 + i * 0.1, "humidity": 55.0, "pressure": 1013.2},
                    }
                ),
            ),
            redis_client=redis_mock,
            now_ts=now + i * 60,
        )
        assert res == "OK"

    slot.refresh_from_db()
    assert "pressure" in slot.supported_metrics
    assert AccountActivityLog.objects.filter(org=org, slot=slot, action="METRIC_AUTODISCOVERED").exists()

    # Valid reading in window + exact resend deduplicated cleanly
    msg_4 = _FakeMsg(
        f"{org.org_id}/p/SP-PIPE-1/t",
        json.dumps(
            {
                "v": 1,
                "uid": "SP-PIPE-1",
                "ts": now + 180 - 10,
                "m": {"temp": 24.5, "humidity": 55.0},
            }
        ),
    )
    ok_4 = handle_message(msg_4, redis_client=redis_mock, now_ts=now + 180)
    assert ok_4 == "OK"
    dup = handle_message(msg_4, redis_client=redis_mock, now_ts=now + 180)
    assert dup == "DUPLICATE"

    # Drain Redis stream -> TimescaleDB/Postgres SensorTelemetry rows
    drained = drain_realtime_stream(redis_client=redis_mock)
    assert drained["inserted"] == 4
    rows = list(SensorTelemetry.objects.filter(org_id=org.org_id, slot=slot))
    assert len(rows) == 4
    assert sum(1 for r in rows if r.clock_drift) == 3

    # Connectivity status LWT
    st = handle_message(
        _FakeMsg(f"{org.org_id}/p/SP-PIPE-1/st", json.dumps({"uid": "SP-PIPE-1", "st": "OFFLINE"})),
        redis_client=redis_mock,
    )
    assert st == "OK"
    assert redis_mock.hget("unit:status:SP-PIPE-1", "state") == "OFFLINE"
