"""Tests for telemetry REST views and authenticated scoped WebSocket consumers."""

from __future__ import annotations

import asyncio

import pytest
from channels.testing import WebsocketCommunicator
from django.utils import timezone

from apps.accounts.models import AccountRoleScope
from apps.devices.models import DeviceUnit, SensorSlot
from apps.telemetry.models import MetricHourlyAggregate, SensorTelemetry
from config.asgi import application
from tests.conftest import auth_headers_for


@pytest.mark.django_db
def test_telemetry_rest_endpoints_history_latest_aggregates_and_metrics(api_client, org_factory, user_factory):
    org = org_factory("Telemetry REST Org")
    viewer = user_factory(org=org, role="viewer")
    unit = DeviceUnit.objects.create(unit_id="SP-TEL-1", hardware_id="HW-TEL-1", state="BOUND")
    slot = SensorSlot.objects.create(org=org, name="Lab 2", active_unit=unit, provisioning_status="PROVISIONED")
    blocked_slot = SensorSlot.objects.create(org=org, name="Lab 3")
    AccountRoleScope.objects.create(org=org, user=viewer, role="viewer", slot=slot)

    now = timezone.now()
    SensorTelemetry.objects.create(
        server_received_ts=now,
        device_ts=now,
        org=org,
        slot=slot,
        unit_id="SP-TEL-1",
        metrics={"temp": 21.4, "humidity": 48.0},
    )
    MetricHourlyAggregate.objects.create(
        bucket_hr=now.replace(minute=0, second=0, microsecond=0),
        org_id=org.org_id,
        slot_id=slot.id,
        metric_id="temp",
        avg_val=21.4,
        min_val=21.0,
        max_val=21.8,
        stddev_val=0.2,
        sample_count=10,
    )

    h = auth_headers_for(viewer, org=org, roles=["viewer"])
    cat = api_client.get("/api/v1/telemetry/metrics/", **h)
    assert cat.status_code == 200
    assert {m["metric_key"] for m in cat.json()} >= {"temp", "humidity", "pressure"}

    hist = api_client.get(f"/api/v1/slots/{slot.id}/telemetry/", **h)
    assert hist.status_code == 200
    assert len(hist.json()) == 1
    assert hist.json()[0]["jalali_ts"]

    latest = api_client.get(f"/api/v1/slots/{slot.id}/telemetry/latest/", **h)
    assert latest.status_code == 200
    assert latest.json()["metrics"]["temp"] == 21.4

    agg = api_client.get(f"/api/v1/slots/{slot.id}/telemetry/aggregates/?metric=temp", **h)
    assert agg.status_code == 200
    assert agg.json()[0]["sample_count"] == 10

    # Blocked out-of-scope slot returns 404
    assert api_client.get(f"/api/v1/slots/{blocked_slot.id}/telemetry/", **h).status_code == 404


@pytest.mark.django_db(transaction=True)
def test_ws_slot_telemetry_and_scoped_alerts_consumers(org_factory, user_factory):
    from channels.layers import get_channel_layer

    org = org_factory("WS Org")
    owner = user_factory(org=org, role="owner", username="ws_owner")
    viewer = user_factory(org=org, role="viewer", username="ws_viewer")
    s1 = SensorSlot.objects.create(org=org, name="WS Allowed")
    s2 = SensorSlot.objects.create(org=org, name="WS Blocked")
    AccountRoleScope.objects.create(org=org, user=viewer, role="viewer", slot=s1)

    viewer_token = auth_headers_for(viewer, org=org, roles=["viewer"])["HTTP_AUTHORIZATION"].removeprefix("Bearer ")
    owner_token = auth_headers_for(owner, org=org, roles=["owner"])["HTTP_AUTHORIZATION"].removeprefix("Bearer ")
    _ = owner_token

    async def _run():
        # Unauthenticated socket rejected (4401)
        unauth = WebsocketCommunicator(application, f"/ws/slots/{s1.id}/telemetry")
        ok_unauth, code_unauth = await unauth.connect()
        assert not ok_unauth
        assert code_unauth == 4401

        # Scoped viewer rejected on s2 (4403)
        denied_comm = WebsocketCommunicator(application, f"/ws/slots/{s2.id}/telemetry?token={viewer_token}")
        ok_denied, code_denied = await denied_comm.connect()
        assert not ok_denied
        assert code_denied == 4403

        # Scoped viewer accepted on s1 and receives live push
        slot_comm = WebsocketCommunicator(application, f"/ws/slots/{s1.id}/telemetry?token={viewer_token}")
        connected, _ = await slot_comm.connect()
        assert connected

        alert_comm = WebsocketCommunicator(application, f"/ws/alerts/?token={viewer_token}")
        a_connected, _ = await alert_comm.connect()
        assert a_connected

        layer = get_channel_layer()
        await layer.group_send(
            f"telemetry_{org.org_id}_{s1.id}",
            {"type": "telemetry.live", "payload": {"kind": "live", "slot_id": s1.id, "st": "ACTIVE"}},
        )
        msg = await slot_comm.receive_json_from()
        assert msg["kind"] == "live"

        # OrgAlertConsumer filters out alerts on s2 and delivers alerts on s1
        await layer.group_send(
            f"alerts_{org.org_id}",
            {"type": "alert.event", "payload": {"alert_id": "a2", "slot_id": s2.id}},
        )
        await layer.group_send(
            f"alerts_{org.org_id}",
            {"type": "alert.event", "payload": {"alert_id": "a1", "slot_id": s1.id}},
        )
        alert_msg = await alert_comm.receive_json_from()
        assert alert_msg["alert_id"] == "a1"

        await slot_comm.disconnect()
        await alert_comm.disconnect()

    asyncio.run(_run())
