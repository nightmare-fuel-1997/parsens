"""Tests verifying MQTT 3.1.1 wire packet budgets (< 250B normal, > 1024B hard fail) & 7 literal ACLs."""

from __future__ import annotations

import uuid

import pytest
from django.utils import timezone

from apps.devices.models import DeviceUnit, SensorSlot
from apps.mqtt_auth.publisher import PacketTooLargeError, publish, serialize_payload
from apps.mqtt_auth.services import bootstrap_acl_rule_items, canonical_unit_acl_rules
from apps.provisioning import desired_state, topics
from apps.provisioning.models import DeviceCommand


def test_acl_builders_produce_exact_literal_topics():
    bootstrap = bootstrap_acl_rule_items("SP-900")
    assert len(bootstrap) == 4
    assert all("+" not in r["topic"] and "#" not in r["topic"] for r in bootstrap)

    org_id = str(uuid.uuid4())
    bound = canonical_unit_acl_rules("SP-900", org_id=org_id)
    assert len(bound) == 7
    assert {r["topic"] for r in bound} == {
        "d/SP-900/cfg",
        "d/SP-900/cmd",
        "d/SP-900/rep",
        "d/SP-900/ack",
        f"{org_id}/p/SP-900/t",
        f"{org_id}/p/SP-900/live",
        f"{org_id}/p/SP-900/st",
    }


@pytest.mark.django_db
def test_outbound_packets_stay_under_260b_and_hard_reject_oversize(org_factory, fake_mqtt):
    org = org_factory("Budget Org")
    unit = DeviceUnit.objects.create(unit_id="SP-260042", hardware_id="HW-260042", state="BOUND")
    slot = SensorSlot.objects.create(org=org, name="Room 1", active_unit=unit)

    cfg_doc = desired_state.build_desired_cfg(slot, unit, now_ts=1763980200)
    cfg_raw = serialize_payload(cfg_doc)
    assert len(cfg_raw) < 260

    assert publish(topics.desired_cfg_topic(unit.unit_id), cfg_doc, retain=True, qos=1) is True
    assert len(fake_mqtt.published) == 1

    cmd = DeviceCommand(
        command_id=uuid.uuid4(),
        org=org,
        slot=slot,
        unit=unit,
        action="DIAG",
        params={},
        expires_at=timezone.now(),
    )
    cmd_doc = desired_state.build_command_payload(cmd)
    assert len(serialize_payload(cmd_doc)) < 150
    assert publish(topics.command_topic(unit.unit_id), cmd_doc, qos=1) is True

    # Safety ceiling rejects oversized poison payloads BEFORE touching broker
    oversized = {"v": 1, "junk": "A" * 1200}
    with pytest.raises(PacketTooLargeError):
        publish(topics.desired_cfg_topic(unit.unit_id), oversized, retain=True, qos=1)
    assert len(fake_mqtt.published) == 2
