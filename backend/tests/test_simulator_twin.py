"""Tests for the STM32 + 4G SensorPackTwin hardware simulator."""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from simulator.twin import (  # noqa: E402
    MAX_HARDWARE_BUFFER_BYTES,
    FirmwareBufferOverflow,
    SensorPackTwin,
    mqtt_wire_bytes,
)


def test_twin_monotonic_cfg_commands_and_pressure_optional():
    org_id = str(uuid.uuid4())
    twin = SensorPackTwin(unit_id="SP-SIM-1", has_pressure=False)

    # Receives v1 config -> applies & emits APPLIED report
    cfg_v2 = json.dumps({"v": 1, "cv": 2, "uid": "SP-SIM-1", "org": org_id, "intv": 60}).encode()
    rep_t, rep_b = twin.on_cfg_message(cfg_v2, now_ts=1763980200)
    assert rep_t == "d/SP-SIM-1/rep"
    assert json.loads(rep_b)["cv"] == 2
    assert twin.org_id == org_id

    # Stale cv < applied_cv is ignored cleanly
    stale_cfg = json.dumps({"v": 1, "cv": 1, "org": org_id}).encode()
    assert twin.on_cfg_message(stale_cfg) is None

    # DIAG command returns 2 packets (ACK + SUCCESS diagnostics)
    cmd_raw = json.dumps({"v": 1, "cid": "c1", "act": "DIAG", "p": {}, "exp": 2000000000}).encode()
    acks = twin.on_cmd_message(cmd_raw, now_ts=1763980210)
    assert len(acks) == 2
    assert json.loads(acks[0][1])["st"] == "ACK"
    assert json.loads(acks[1][1])["res"]["sens_ok"] is True

    # Pressure omitted when has_pressure=False, included when True
    t1, b1 = twin.build_telemetry_packet(temp=24.2, humidity=55.1, pressure=1012.3, now_ts=1763980260)
    assert "pressure" not in json.loads(b1)["m"]
    assert mqtt_wire_bytes(t1, b1) < 250

    twin.has_pressure = True
    t2, b2 = twin.build_telemetry_packet(temp=24.2, humidity=55.1, pressure=1012.3, now_ts=1763980260)
    assert json.loads(b2)["m"]["pressure"] == 1012.3
    assert mqtt_wire_bytes(t2, b2) <= MAX_HARDWARE_BUFFER_BYTES

    # Live Auto-RoC lifecycle transitions cleanly
    lt, lb = twin.build_live_packet(state="STARTED", trig="temp", delta=1.5, now_ts=1763980270)
    assert lt.endswith("/live") and json.loads(lb)["st"] == "STARTED"
    twin.build_live_packet(state="ENDED", trig="temp", delta=0.1, now_ts=1763980300)
    assert twin.live_state == "IDLE"

    # Rejects inbound poison packet exceeding 1,536 bytes
    poison = json.dumps({"v": 1, "cv": 99, "junk": "X" * 1600}).encode()
    with pytest.raises(FirmwareBufferOverflow):
        twin.on_cfg_message(poison)
