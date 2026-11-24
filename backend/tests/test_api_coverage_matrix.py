"""End-to-end API, RBAC, provisioning, alert, export, WS, and subscriber coverage matrix."""

from __future__ import annotations

import json
import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import OrgMember
from apps.accounts.permissions import RequireRole, scoped_groups
from apps.alerts.models import AlertInstance
from apps.devices.models import DeviceUnit, SensorSlot
from apps.provisioning.models import InstallationRequest
from apps.system_config.models import SystemConfiguration
from apps.telemetry.consumers import REALTIME_STREAM, drain_realtime_stream, ingest_stream_entries
from apps.telemetry.models import MetricHourlyAggregate, SensorTelemetry
from apps.telemetry.ws import authenticate_ws_scope, max_ws_connections_per_user
from parsense.subscriber.dlq import DLQ_STREAM
from parsense.subscriber.main import handle_message
from tests.conftest import InMemoryRedis, auth_headers_for


class _FakeMsg:
    def __init__(self, topic: str, payload: bytes | str):
        self.topic = topic
        self.payload = payload if isinstance(payload, bytes) else payload.encode("utf-8")


@pytest.mark.django_db
def test_telemetry_ws_consumers_and_exports_coverage(api_client, org_factory, user_factory, redis_mock):
    org = org_factory("Telemetry Matrix Org")
    owner = user_factory(org=org, role="owner", username="tm_owner")
    inactive = user_factory(org=org, role="viewer", username="tm_inactive")
    h_owner = auth_headers_for(owner, org=org, roles=["owner"])
    tok_owner = h_owner["HTTP_AUTHORIZATION"].removeprefix("Bearer ")
    tok_inactive = auth_headers_for(inactive, org=org, roles=["viewer"])["HTTP_AUTHORIZATION"].removeprefix("Bearer ")

    inactive.is_active = False
    inactive.save(update_fields=["is_active"])

    # WS auth header fallback + invalid JWT + inactive user + dynamic max connections
    u_hdr, c_hdr = authenticate_ws_scope(
        {"query_string": b"", "headers": [(b"authorization", f"Bearer {tok_owner}".encode("utf-8"))]}
    )
    assert u_hdr.id == owner.id
    assert c_hdr["org_id"] == str(org.org_id)
    assert authenticate_ws_scope({"query_string": b"token=invalid.jwt.value", "headers": []}) == (None, None)
    assert authenticate_ws_scope({"query_string": f"token={tok_inactive}".encode("utf-8"), "headers": []}) == (
        None,
        None,
    )
    SystemConfiguration.objects.update_or_create(key="ws_max_connections_per_user", defaults={"value": "9"})
    assert max_ws_connections_per_user() == 9

    slot = SensorSlot.objects.create(
        org=org,
        name="Lab Pressure Chamber",
        supported_metrics=["temp", "humidity", "pressure"],
    )

    # Empty latest returns 404
    assert api_client.get(f"/api/v1/slots/{slot.id}/telemetry/latest/", **h_owner).status_code == 404

    # Corrupt stream entry quarantined to DLQ + xacked; poison entry max_deliveries quarantined
    assert ingest_stream_entries([], redis_client=redis_mock) == {"inserted": 0, "acked": 0, "dlq": 0}
    bad_ingest = ingest_stream_entries(
        [("1-0", {"org_id": str(org.org_id), "slot_id": slot.id, "ts": "bad-int", "m": "{}"})],
        redis_client=redis_mock,
    )
    assert bad_ingest["dlq"] == 1
    assert redis_mock.xlen(DLQ_STREAM) == 1

    class _PoisonRedis(InMemoryRedis):
        def xpending_range(self, stream: str, group: str, min: str = "-", max: str = "+", count: int = 100):
            msgs = self.streams.get(stream, [])
            if not msgs:
                return []
            eid = msgs[0][0]
            self.groups.setdefault((stream, group), {"cursor": 0, "pending": set(), "acked": set()})["pending"].add(eid)
            return [{"message_id": eid, "times_delivered": 3}]

        def xrange(self, stream: str, min: str = "-", max: str = "+", count: int = 1):
            return [m for m in self.streams.get(stream, []) if m[0] == min][:count]

    pr = _PoisonRedis()
    pr.xadd(REALTIME_STREAM, {"org_id": str(org.org_id), "slot_id": str(slot.id)})
    drain_realtime_stream(redis_client=pr)
    assert pr.xlen(DLQ_STREAM) == 1

    # Seed telemetry + hourly aggregate and exercise date filters + CSV/XLSX exports
    now = timezone.now().replace(minute=30, second=0, microsecond=0)
    SensorTelemetry.objects.create(
        server_received_ts=now,
        device_ts=now,
        org=org,
        slot=slot,
        unit_id="SP-TM-1",
        metrics={"temp": 22.5, "humidity": 49.0, "pressure": 1011.2},
        clock_drift=True,
    )
    MetricHourlyAggregate.objects.create(
        bucket_hr=now.replace(minute=0),
        org_id=org.org_id,
        slot_id=slot.id,
        metric_id="temp",
        avg_val=20.0,
        min_val=15.0,
        max_val=28.0,
        stddev_val=4.5,
        sample_count=12,
    )

    iso_start = (now - timedelta(hours=1)).isoformat()
    iso_end = (now + timedelta(hours=1)).isoformat()
    assert (
        api_client.get(f"/api/v1/slots/{slot.id}/telemetry/", {"start": "invalid-ts"}, **h_owner).status_code == 400
    )
    assert api_client.get(f"/api/v1/slots/{slot.id}/telemetry/", {"end": "invalid-ts"}, **h_owner).status_code == 400
    h_ok = api_client.get(
        f"/api/v1/slots/{slot.id}/telemetry/",
        {"start": iso_start, "end": iso_end, "limit": "notint"},
        **h_owner,
    )
    assert h_ok.status_code == 200
    assert len(h_ok.json()) == 1

    assert (
        api_client.get(f"/api/v1/slots/{slot.id}/telemetry/aggregates/", {"start": "bad"}, **h_owner).status_code
        == 400
    )
    assert (
        api_client.get(f"/api/v1/slots/{slot.id}/telemetry/aggregates/", {"end": "bad"}, **h_owner).status_code == 400
    )
    agg_ok = api_client.get(
        f"/api/v1/slots/{slot.id}/telemetry/aggregates/",
        {"metric": "temp", "start": iso_start, "end": iso_end},
        **h_owner,
    )
    assert agg_ok.status_code == 200
    assert agg_ok.json()[0]["high_variance"] is True

    assert (
        api_client.get(
            f"/api/v1/slots/{slot.id}/telemetry/export/", {"export_format": "pdf"}, **h_owner
        ).status_code
        == 400
    )
    assert (
        api_client.get(f"/api/v1/slots/{slot.id}/telemetry/export/", {"start": "bad"}, **h_owner).status_code == 400
    )
    assert (
        api_client.get(f"/api/v1/slots/{slot.id}/telemetry/export/", {"end": "bad"}, **h_owner).status_code == 400
    )
    csv_res = api_client.get(
        f"/api/v1/slots/{slot.id}/telemetry/export/",
        {"export_format": "csv", "start": iso_start, "end": iso_end},
        **h_owner,
    )
    assert csv_res.status_code == 200
    assert b"pressure_hpa" in csv_res.content

    xlsx_res = api_client.get(
        f"/api/v1/slots/{slot.id}/telemetry/export/",
        {"export_format": "xlsx", "start": iso_start, "end": iso_end},
        **h_owner,
    )
    assert xlsx_res.status_code == 200
    assert xlsx_res.content[:2] == b"PK"


@pytest.mark.django_db
def test_units_groups_and_slots_api_coverage(api_client, org_factory, user_factory, fake_mqtt):
    org = org_factory("Devices Matrix Org")
    owner = user_factory(org=org, role="owner", username="dm_owner")
    viewer = user_factory(org=org, role="viewer", username="dm_viewer")
    hw_staff = user_factory(username="dm_hw", is_platform_staff=True, staff_role="hardware")

    owner_h = auth_headers_for(owner, org=org, roles=["owner"])
    viewer_h = auth_headers_for(viewer, org=org, roles=["viewer"])
    hw_h = auth_headers_for(hw_staff, org=org, roles=[], extra_claims={"is_platform_staff": True})

    # Platform unit inventory listing & error guards
    assert api_client.get("/api/v1/platform/devices/units/", **owner_h).status_code == 403
    assert (
        api_client.post("/api/v1/platform/devices/units/", {"unit_id": ""}, **hw_h, format="json").status_code == 400
    )
    u1_res = api_client.post(
        "/api/v1/platform/devices/units/",
        {"unit_id": "SP-COV-1", "hardware_id": "HW-COV-1", "model": "PS-4G"},
        **hw_h,
        format="json",
    )
    assert u1_res.status_code == 201
    assert (
        api_client.post(
            "/api/v1/platform/devices/units/",
            {"unit_id": "SP-COV-1", "hardware_id": "HW-DIFF"},
            **hw_h,
            format="json",
        ).status_code
        == 409
    )
    assert (
        api_client.post(
            "/api/v1/platform/devices/units/",
            {"unit_id": "SP-DIFF", "hardware_id": "HW-COV-1"},
            **hw_h,
            format="json",
        ).status_code
        == 409
    )

    u2_res = api_client.post(
        "/api/v1/platform/devices/units/",
        {"unit_id": "SP-COV-2", "hardware_id": "HW-COV-2"},
        **hw_h,
        format="json",
    )
    assert u2_res.status_code == 201
    u2_claim = u2_res.json()["claim_code"]

    list_u = api_client.get("/api/v1/platform/devices/units/?state=REGISTERED", **hw_h)
    assert list_u.status_code == 200
    assert list_u.json()["count"] >= 2

    # Rotate credentials, reissue claim code, retire & conflict checks
    assert api_client.post("/api/v1/platform/devices/units/MISSING/credential/", {}, **hw_h, format="json").status_code == 404
    rot_res = api_client.post(
        "/api/v1/platform/devices/units/SP-COV-1/credential/", {"reason": "rotation"}, **hw_h, format="json"
    )
    assert rot_res.status_code == 200
    assert rot_res.json()["mqtt_password"]

    assert api_client.post("/api/v1/platform/devices/units/MISSING/claim-code/", {}, **hw_h, format="json").status_code == 404
    reclaim_res = api_client.post("/api/v1/platform/devices/units/SP-COV-1/claim-code/", {}, **hw_h, format="json")
    assert reclaim_res.status_code == 200
    assert reclaim_res.json()["claim_code"]

    assert api_client.post("/api/v1/platform/devices/units/SP-COV-1/retire/", {}, **hw_h, format="json").status_code == 400
    retire_res = api_client.post(
        "/api/v1/platform/devices/units/SP-COV-1/retire/", {"reason": "damaged"}, **hw_h, format="json"
    )
    assert retire_res.status_code == 200
    assert retire_res.json()["state"] == "RETIRED"
    assert (
        api_client.post("/api/v1/platform/devices/units/SP-COV-1/credential/", {}, **hw_h, format="json").status_code
        == 409
    )
    assert (
        api_client.post("/api/v1/platform/devices/units/SP-COV-1/claim-code/", {}, **hw_h, format="json").status_code
        == 409
    )

    # Groups detail / update / delete + duplicate guards
    g1 = api_client.post("/api/v1/groups/", {"name": "Zone A"}, **owner_h, format="json").json()
    g2 = api_client.post("/api/v1/groups/", {"name": "Zone B"}, **owner_h, format="json").json()
    assert api_client.post("/api/v1/groups/", {"name": "Zone A"}, **owner_h, format="json").status_code == 409
    assert api_client.get(f"/api/v1/groups/{g1['id']}/", **owner_h).status_code == 200
    assert api_client.patch(f"/api/v1/groups/{g1['id']}/", {"name": "Zone B"}, **owner_h, format="json").status_code == 409
    assert api_client.patch(f"/api/v1/groups/{g1['id']}/", {"name": "Zone A2"}, **viewer_h, format="json").status_code == 403
    grp_upd = api_client.patch(
        f"/api/v1/groups/{g1['id']}/",
        {"name": "Zone A2", "code": "ZA", "description": "Updated hall"},
        **owner_h,
        format="json",
    )
    assert grp_upd.status_code == 200
    assert api_client.delete(f"/api/v1/groups/{g2['id']}/", **owner_h).status_code == 204
    assert api_client.get(f"/api/v1/groups/{g2['id']}/", **owner_h).status_code == 404

    # Slots CRUD, RoC config, replace-unit errors, and delete guards
    assert (
        api_client.post("/api/v1/slots/", {"name": "Bad Group Slot", "group_id": 99999}, **owner_h, format="json").status_code
        == 400
    )
    s1 = api_client.post("/api/v1/slots/", {"name": "Room S1", "group_id": g1["id"]}, **owner_h, format="json").json()
    s2 = api_client.post("/api/v1/slots/", {"name": "Room S2"}, **owner_h, format="json").json()
    assert api_client.post("/api/v1/slots/", {"name": "Room S1"}, **owner_h, format="json").status_code == 409
    assert len(api_client.get(f"/api/v1/slots/?group_id={g1['id']}", **owner_h).json()) == 1
    assert api_client.get(f"/api/v1/slots/{s1['id']}/", **owner_h).status_code == 200

    assert (
        api_client.patch(f"/api/v1/slots/{s1['id']}/", {"name": "Room S2"}, **owner_h, format="json").status_code == 409
    )
    assert (
        api_client.patch(f"/api/v1/slots/{s1['id']}/", {"group_id": 99999}, **owner_h, format="json").status_code == 400
    )
    upd_s = api_client.patch(
        f"/api/v1/slots/{s1['id']}/",
        {"name": "Room S1 Updated", "code": "R1", "location_note": "Floor 2", "report_interval_sec": 120},
        **owner_h,
        format="json",
    )
    assert upd_s.status_code == 200
    assert upd_s.json()["report_interval_sec"] == 120

    assert api_client.get(f"/api/v1/slots/{s1['id']}/roc-config/", **owner_h).status_code == 200
    assert (
        api_client.put(f"/api/v1/slots/{s1['id']}/roc-config/", {"enabled": False}, **viewer_h, format="json").status_code
        == 403
    )
    roc_ok = api_client.put(
        f"/api/v1/slots/{s1['id']}/roc-config/",
        {"enabled": True, "thresholds": {"temp": 1.25}, "settling_hold_sec": 40},
        **owner_h,
        format="json",
    )
    assert roc_ok.status_code == 200
    assert roc_ok.json()["roc_config"]["settling_hold_sec"] == 40

    # Replace-unit error paths + valid bind on s1
    assert (
        api_client.post(
            "/api/v1/slots/99999/replace-unit/",
            {"new_unit_id": "SP-COV-2", "claim_code": u2_claim},
            **owner_h,
            format="json",
        ).status_code
        == 404
    )
    assert (
        api_client.post(
            f"/api/v1/slots/{s1['id']}/replace-unit/",
            {"new_unit_id": "MISSING-U", "claim_code": "123"},
            **owner_h,
            format="json",
        ).status_code
        == 404
    )
    assert (
        api_client.post(
            f"/api/v1/slots/{s1['id']}/replace-unit/",
            {"new_unit_id": "SP-COV-1", "claim_code": "123"},
            **owner_h,
            format="json",
        ).status_code
        == 409
    )
    assert (
        api_client.post(
            f"/api/v1/slots/{s1['id']}/replace-unit/",
            {"new_unit_id": "SP-COV-2", "claim_code": "WRONG"},
            **owner_h,
            format="json",
        ).status_code
        == 403
    )
    ok_rep = api_client.post(
        f"/api/v1/slots/{s1['id']}/replace-unit/",
        {"new_unit_id": "SP-COV-2", "claim_code": u2_claim, "replace_reason": "initial mount"},
        **owner_h,
        format="json",
    )
    assert ok_rep.status_code == 200
    # Bound slot cannot be deleted (409), clean slot s2 can be deleted (204)
    assert api_client.delete(f"/api/v1/slots/{s1['id']}/", **owner_h).status_code == 409
    assert api_client.delete(f"/api/v1/slots/{s2['id']}/", **owner_h).status_code == 204


@pytest.mark.django_db
def test_provisioning_commands_and_live_subscriber_coverage(api_client, org_factory, user_factory, redis_mock, fake_mqtt):
    org = org_factory("Provision Matrix Org")
    owner = user_factory(org=org, role="owner", username="pm_owner")
    operator = user_factory(org=org, role="operator", username="pm_op")
    viewer = user_factory(org=org, role="viewer", username="pm_view")
    admin_staff = user_factory(username="pm_admin", is_platform_staff=True, staff_role="admin")
    installer1 = user_factory(username="pm_inst1", is_platform_staff=True, staff_role="installer")
    installer2 = user_factory(username="pm_inst2", is_platform_staff=True, staff_role="installer")
    hw_staff = user_factory(username="pm_hw", is_platform_staff=True, staff_role="hardware")

    owner_h = auth_headers_for(owner, org=org, roles=["owner"])
    op_h = auth_headers_for(operator, org=org, roles=["operator"])
    view_h = auth_headers_for(viewer, org=org, roles=["viewer"])
    admin_h = auth_headers_for(admin_staff, roles=[], extra_claims={"is_platform_staff": True})
    inst1_h = auth_headers_for(installer1, roles=[], extra_claims={"is_platform_staff": True})
    inst2_h = auth_headers_for(installer2, roles=[], extra_claims={"is_platform_staff": True})
    hw_h = auth_headers_for(hw_staff, roles=[], extra_claims={"is_platform_staff": True})

    u = api_client.post(
        "/api/v1/platform/devices/units/",
        {"unit_id": "SP-PROV-1", "hardware_id": "HW-PROV-1"},
        **hw_h,
        format="json",
    ).json()
    claim = u["claim_code"]

    # Reject path
    req_rej = api_client.post("/api/v1/provisioning/requests/", {"requested_slot_count": 1}, **owner_h, format="json").json()
    assert (
        api_client.post(
            f"/api/v1/provisioning/requests/{req_rej['id']}/review/",
            {"decision": "reject"},
            **admin_h,
            format="json",
        ).status_code
        == 400
    )
    assert (
        api_client.post(
            f"/api/v1/provisioning/requests/{req_rej['id']}/review/",
            {"decision": "reject", "reason": "duplicate"},
            **admin_h,
            format="json",
        ).status_code
        == 200
    )
    assert (
        api_client.post(
            f"/api/v1/provisioning/requests/{req_rej['id']}/review/",
            {"decision": "approve", "installer_id": installer1.id},
            **admin_h,
            format="json",
        ).status_code
        == 409
    )

    # List requests as owner & as platform admin
    assert api_client.get("/api/v1/provisioning/requests/", **owner_h).status_code == 200
    assert api_client.get("/api/v1/provisioning/requests/", **admin_h).status_code == 200

    # Approve path -> job list -> wrong installer denied -> bind -> submit
    req_ok = api_client.post("/api/v1/provisioning/requests/", {"requested_slot_count": 1}, **owner_h, format="json").json()
    assert (
        api_client.post(
            f"/api/v1/provisioning/requests/{req_ok['id']}/review/",
            {"decision": "approve"},
            **admin_h,
            format="json",
        ).status_code
        == 400
    )
    rev = api_client.post(
        f"/api/v1/provisioning/requests/{req_ok['id']}/review/",
        {"decision": "approve", "installer_id": installer1.id},
        **admin_h,
        format="json",
    )
    assert rev.status_code == 200
    job_id = rev.json()["job"]["id"]
    assert len(api_client.get("/api/v1/provisioning/jobs/", **inst1_h).json()) == 1
    assert api_client.post(f"/api/v1/provisioning/jobs/{job_id}/session/", **inst2_h, format="json").status_code == 403

    sess_tok = api_client.post(f"/api/v1/provisioning/jobs/{job_id}/session/", **inst1_h, format="json").json()["access_token"]
    sess_h = {"HTTP_AUTHORIZATION": f"Bearer {sess_tok}"}
    bind = api_client.post(
        f"/api/v1/provisioning/jobs/{job_id}/bind/",
        {"unit_id": "SP-PROV-1", "claim_code": claim, "slot_name": "Prov Room"},
        **sess_h,
        format="json",
    )
    assert bind.status_code == 200
    slot_id = bind.json()["slot_id"]
    assert api_client.post(f"/api/v1/provisioning/jobs/{job_id}/submit/", {"notes": "done"}, **sess_h, format="json").status_code == 200
    assert api_client.post(f"/api/v1/provisioning/jobs/{job_id}/submit/", {}, **sess_h, format="json").status_code == 409

    # Device config convergence (`d/{uid}/rep`) -> PROVISIONED
    unit_obj = DeviceUnit.objects.get(unit_id="SP-PROV-1")
    rep_res = handle_message(
        _FakeMsg(
            "d/SP-PROV-1/rep",
            json.dumps({"v": 1, "st": "APPLIED", "cv": unit_obj.desired_config_version, "fw": "1.2.0"}),
        ),
        redis_client=redis_mock,
    )
    assert rep_res == "OK"
    assert SensorSlot.objects.get(pk=slot_id).provisioning_status == "PROVISIONED"

    # Commands, DIAG, REBOOT, desired-config, ACK & suspend/resume
    assert api_client.post(f"/api/v1/slots/{slot_id}/commands/", {"action": "DIAG"}, **view_h, format="json").status_code == 403
    assert api_client.post(f"/api/v1/slots/{slot_id}/commands/", {"action": "NOPE"}, **op_h, format="json").status_code == 400
    cmd_res = api_client.post(f"/api/v1/slots/{slot_id}/commands/", {"action": "DIAG"}, **op_h, format="json")
    assert cmd_res.status_code == 201
    cid = cmd_res.json()["command_id"]
    assert len(api_client.get(f"/api/v1/slots/{slot_id}/commands/", **view_h).json()) == 1

    ack_res = handle_message(
        _FakeMsg("d/SP-PROV-1/ack", json.dumps({"cid": cid, "st": "SUCCESS", "res": {"rssi": -64, "fw": "1.2.1"}})),
        redis_client=redis_mock,
    )
    assert ack_res == "OK"
    diag_get = api_client.get(f"/api/v1/slots/{slot_id}/diagnostics/", **view_h)
    assert diag_get.status_code == 200
    assert diag_get.json()["last_diag"]["rssi"] == -64
    assert api_client.post(f"/api/v1/slots/{slot_id}/diagnostics/", **op_h, format="json").status_code == 202
    assert api_client.post(f"/api/v1/slots/{slot_id}/reboot/", **op_h, format="json").status_code == 202
    assert api_client.get(f"/api/v1/slots/{slot_id}/desired-config/", **view_h).status_code == 200
    assert api_client.post(f"/api/v1/slots/{slot_id}/desired-config/", **op_h, format="json").json()["published"] is True

    # Auto-RoC live stream frames (`STARTED` -> `ACTIVE` -> `ENDED` + invalid DLQ)
    now = 1763980200
    for st in ("STARTED", "ACTIVE", "ENDED"):
        live_ok = handle_message(
            _FakeMsg(
                f"{org.org_id}/p/SP-PROV-1/live",
                json.dumps({"v": 1, "st": st, "ts": now, "m": {"temp": 29.5, "humidity": 44.0}}),
            ),
            redis_client=redis_mock,
            now_ts=now,
        )
        assert live_ok == "OK"
    assert redis_mock.get(f"live:session:{slot_id}") is None
    assert (
        handle_message(
            _FakeMsg(f"{org.org_id}/p/SP-PROV-1/live", json.dumps({"v": 1, "st": "BOGUS"})),
            redis_client=redis_mock,
        )
        == "DLQ"
    )
    assert handle_message(_FakeMsg(f"{org.org_id}/p/SP-PROV-1/live", b"{bad-json"), redis_client=redis_mock) == "DLQ"

    # Suspend & resume slot
    assert api_client.post(f"/api/v1/slots/{slot_id}/suspend/", **op_h, format="json").status_code == 403
    assert api_client.post(f"/api/v1/slots/{slot_id}/suspend/", {"reason": "maint"}, **owner_h, format="json").status_code == 200
    assert api_client.post(f"/api/v1/slots/{slot_id}/suspend/", {"reason": "dup"}, **owner_h, format="json").status_code == 409
    assert api_client.post(f"/api/v1/slots/{slot_id}/resume/", {"reason": "back"}, **owner_h, format="json").status_code == 200


@pytest.mark.django_db
def test_alerts_thresholds_mutes_subscriptions_and_exports_coverage(api_client, org_factory, user_factory):
    org = org_factory("Alerts Matrix Org")
    owner = user_factory(org=org, role="owner", username="am_owner")
    operator = user_factory(org=org, role="operator", username="am_op")
    viewer = user_factory(org=org, role="viewer", username="am_view")
    owner_h = auth_headers_for(owner, org=org, roles=["owner"])
    op_h = auth_headers_for(operator, org=org, roles=["operator"])
    view_h = auth_headers_for(viewer, org=org, roles=["viewer"])

    slot = SensorSlot.objects.create(org=org, name="Cold Room 1")

    # Thresholds CRUD
    assert (
        api_client.post(
            "/api/v1/thresholds/",
            {"slot_id": slot.id, "metric_code": "temp", "max_value": 10.0},
            **view_h,
            format="json",
        ).status_code
        == 403
    )
    t_res = api_client.post(
        "/api/v1/thresholds/",
        {"slot_id": slot.id, "metric_code": "temp", "min_value": 2.0, "max_value": 8.0, "severity": "WARNING"},
        **op_h,
        format="json",
    )
    assert t_res.status_code == 201
    tid = t_res.json()["id"]
    assert len(api_client.get(f"/api/v1/thresholds/?slot_id={slot.id}", **view_h).json()) == 1
    assert api_client.patch(f"/api/v1/thresholds/{tid}/", {"max_value": 9.0}, **op_h, format="json").status_code == 200
    assert api_client.delete(f"/api/v1/thresholds/{tid}/", **op_h).status_code == 204

    # Threshold profiles & slot application
    assert (
        api_client.post(
            "/api/v1/threshold-profiles/",
            {"name": "Cold Chain", "rules": {"temp": {"min_value": 2.0, "max_value": 8.0}}},
            **op_h,
            format="json",
        ).status_code
        == 403
    )
    prof = api_client.post(
        "/api/v1/threshold-profiles/",
        {
            "name": "Cold Chain",
            "description": "2-8C",
            "rules": {"temp": {"min_value": 2.0, "max_value": 8.0, "severity": "CRITICAL"}},
        },
        **owner_h,
        format="json",
    )
    assert prof.status_code == 201
    assert (
        api_client.post("/api/v1/threshold-profiles/", {"name": "Cold Chain", "rules": {}}, **owner_h, format="json").status_code
        == 409
    )
    assert len(api_client.get("/api/v1/threshold-profiles/", **view_h).json()) == 1
    assert (
        api_client.put(
            f"/api/v1/slots/{slot.id}/threshold-profile/",
            {"profile_id": prof.json()["id"]},
            **op_h,
            format="json",
        ).status_code
        == 200
    )

    # Maintenance mutes
    now = timezone.now()
    assert (
        api_client.post(
            "/api/v1/mutes/",
            {"slot_id": slot.id, "starts_at": now.isoformat(), "ends_at": now.isoformat(), "reason": "bad"},
            **op_h,
            format="json",
        ).status_code
        == 400
    )
    assert (
        api_client.post(
            "/api/v1/mutes/",
            {
                "starts_at": now.isoformat(),
                "ends_at": (now + timedelta(hours=1)).isoformat(),
                "reason": "org-wide",
            },
            **op_h,
            format="json",
        ).status_code
        == 403
    )
    mute = api_client.post(
        "/api/v1/mutes/",
        {
            "slot_id": slot.id,
            "starts_at": now.isoformat(),
            "ends_at": (now + timedelta(hours=2)).isoformat(),
            "reason": "defrost",
        },
        **op_h,
        format="json",
    )
    assert mute.status_code == 201
    assert len(api_client.get("/api/v1/mutes/", **view_h).json()) == 1
    assert api_client.delete(f"/api/v1/mutes/{mute.json()['id']}/", **op_h).status_code == 204

    # Alert subscriptions
    sub = api_client.post(
        "/api/v1/alert-subscriptions/",
        {"slot_id": slot.id, "min_severity": "WARNING", "channels": ["in_app", "sms"]},
        **op_h,
        format="json",
    )
    assert sub.status_code == 201
    assert len(api_client.get("/api/v1/alert-subscriptions/", **op_h).json()) == 1
    assert api_client.delete(f"/api/v1/alert-subscriptions/{sub.json()['id']}/", **op_h).status_code == 204

    # Alerts list, CSV/XLSX export, acknowledge, resolve
    alert = AlertInstance.objects.create(
        org=org,
        slot=slot,
        alert_type="THRESHOLD_HIGH",
        metric_code="temp",
        severity="CRITICAL",
        trigger_value=14.0,
        threshold_value=8.0,
        message="Overheat",
    )
    assert len(api_client.get(f"/api/v1/alerts/?status=ACTIVE_TIER_1&severity=CRITICAL&slot_id={slot.id}", **owner_h).json()) == 1
    assert api_client.get("/api/v1/alerts/export/?export_format=bad", **owner_h).status_code == 400
    assert api_client.get("/api/v1/alerts/export/?export_format=csv", **owner_h).status_code == 200
    xlsx = api_client.get("/api/v1/alerts/export/?export_format=xlsx", **owner_h)
    assert xlsx.status_code == 200
    assert xlsx.content[:2] == b"PK"

    assert api_client.post(f"/api/v1/alerts/{alert.alert_id}/acknowledge/", {}, **view_h, format="json").status_code == 403
    assert (
        api_client.post(f"/api/v1/alerts/{alert.alert_id}/acknowledge/", {"note": "on it"}, **op_h, format="json").status_code
        == 200
    )
    assert (
        api_client.post(
            f"/api/v1/alerts/{alert.alert_id}/resolve/", {"reason": "door closed"}, **op_h, format="json"
        ).status_code
        == 200
    )
    assert api_client.post(f"/api/v1/alerts/{alert.alert_id}/acknowledge/", {}, **op_h, format="json").status_code == 409
    assert api_client.post(f"/api/v1/alerts/{uuid.uuid4()}/resolve/", {}, **op_h, format="json").status_code == 404


@pytest.mark.django_db
def test_accounts_members_scopes_platform_and_support_coverage(api_client, org_factory, user_factory, redis_mock):
    org = org_factory("Accounts Matrix Org")
    owner = user_factory(org=org, role="owner", username="acc_owner", email="acc_owner@parsense.ir")
    support = user_factory(username="acc_supp", is_platform_staff=True, staff_role="support")
    admin = user_factory(username="acc_admin", is_platform_staff=True, staff_role="admin")
    owner_h = auth_headers_for(owner, org=org, roles=["owner"])
    supp_h = auth_headers_for(support, roles=[], extra_claims={"is_platform_staff": True})
    admin_h = auth_headers_for(admin, roles=[], extra_claims={"is_platform_staff": True})

    grp = api_client.post("/api/v1/groups/", {"name": "S Group"}, **owner_h, format="json").json()
    slot = api_client.post("/api/v1/slots/", {"name": "S Slot", "group_id": grp["id"]}, **owner_h, format="json").json()

    # Org members invite, role change, scopes, deactivate & last-owner guards
    assert len(api_client.get("/api/v1/org/members/", **owner_h).json()) == 1
    assert (
        api_client.post(
            "/api/v1/org/members/",
            {"email": "badphone@parsense.ir", "phone_number": "abc", "role": "viewer"},
            **owner_h,
            format="json",
        ).status_code
        == 400
    )
    inv = api_client.post(
        "/api/v1/org/members/",
        {"email": "newop@parsense.ir", "phone_number": "+989121112233", "role": "viewer"},
        **owner_h,
        format="json",
    )
    assert inv.status_code == 201
    mid = inv.json()["member_id"]
    assert (
        api_client.post(
            "/api/v1/org/members/", {"email": "newop@parsense.ir", "role": "viewer"}, **owner_h, format="json"
        ).status_code
        == 409
    )
    assert (
        api_client.post(
            "/api/v1/org/members/", {"username": support.username, "role": "viewer"}, **owner_h, format="json"
        ).status_code
        == 409
    )

    owner_member = OrgMember.objects.get(org=org, user=owner)
    assert api_client.patch(f"/api/v1/org/members/{owner_member.id}/", {"role": "viewer"}, **owner_h, format="json").status_code == 409
    assert api_client.post(f"/api/v1/org/members/{owner_member.id}/deactivate/", {}, **owner_h, format="json").status_code == 409

    assert api_client.patch(f"/api/v1/org/members/{mid}/", {"role": "operator"}, **owner_h, format="json").status_code == 200
    sc_put = api_client.put(
        f"/api/v1/org/members/{mid}/scopes/",
        {"scopes": [{"slot_id": slot["id"], "role": "operator"}]},
        **owner_h,
        format="json",
    )
    assert sc_put.status_code == 200
    assert len(api_client.get(f"/api/v1/org/members/{mid}/scopes/", **owner_h).json()["scopes"]) == 1

    # Helper scoped_groups & RequireRole check
    member_user = OrgMember.objects.get(pk=mid).user
    assert list(scoped_groups(member_user, org.org_id).values_list("id", flat=True)) == [grp["id"]]
    assert RequireRole("owner").has_permission(type("R", (), {"auth": type("A", (), {"payload": {"roles": ["owner"]}})()})(), None)

    assert api_client.post(f"/api/v1/org/members/{mid}/deactivate/", {}, **owner_h, format="json").status_code == 200

    # Platform org detail / patch
    assert api_client.get("/api/v1/platform/orgs/", **admin_h).status_code == 200
    assert api_client.get(f"/api/v1/platform/orgs/{org.org_id}/", **admin_h).status_code == 200
    assert api_client.get(f"/api/v1/platform/orgs/{uuid.uuid4()}/", **admin_h).status_code == 404
    upd_org = api_client.patch(
        f"/api/v1/platform/orgs/{org.org_id}/",
        {"name": "Accounts Matrix Updated", "contact_email": "ops@parsense.ir", "is_active": True},
        **admin_h,
        format="json",
    )
    assert upd_org.status_code == 200
    assert upd_org.json()["name"] == "Accounts Matrix Updated"

    # Audited support session + slot provisioning / alert force-resolve / task dispatch
    assert api_client.post("/api/v1/platform/support/session/", {"org_id": str(org.org_id)}, **supp_h, format="json").status_code == 400
    sess = api_client.post(
        "/api/v1/platform/support/session/",
        {"org_id": str(org.org_id), "incident_id": "INC-900", "reason": "investigation"},
        **supp_h,
        format="json",
    )
    assert sess.status_code == 200
    supp_sess_h = {"HTTP_AUTHORIZATION": f"Bearer {sess.json()['access_token']}"}

    slot_obj = SensorSlot.objects.get(pk=slot["id"])
    slot_obj.provisioning_status = "PROVISIONED"
    slot_obj.save(update_fields=["provisioning_status"])

    assert (
        api_client.post(
            f"/api/v1/platform/support/slots/{slot['id']}/provisioning/",
            {"action": "bad"},
            **supp_sess_h,
            format="json",
        ).status_code
        == 400
    )
    assert (
        api_client.post(
            f"/api/v1/platform/support/slots/{slot['id']}/provisioning/",
            {"action": "suspend", "reason": "fault"},
            **supp_sess_h,
            format="json",
        ).status_code
        == 200
    )
    assert (
        api_client.post(
            f"/api/v1/platform/support/slots/{slot['id']}/provisioning/",
            {"action": "resume", "reason": "cleared"},
            **supp_sess_h,
            format="json",
        ).status_code
        == 200
    )

    al = AlertInstance.objects.create(
        org=org, slot=slot_obj, alert_type="DEVICE_OFFLINE", severity="CRITICAL", message="lost"
    )
    assert (
        api_client.post(
            f"/api/v1/platform/support/alerts/{al.alert_id}/force-resolve/",
            {"reason": ""},
            **supp_sess_h,
            format="json",
        ).status_code
        == 400
    )
    assert (
        api_client.post(
            f"/api/v1/platform/support/alerts/{al.alert_id}/force-resolve/",
            {"reason": "hardware checked"},
            **supp_sess_h,
            format="json",
        ).status_code
        == 200
    )

    assert (
        api_client.post(
            "/api/v1/platform/support/tasks/dispatch/",
            {"task": "unknown", "reason": "bad"},
            **supp_sess_h,
            format="json",
        ).status_code
        == 400
    )
    for task_payload in (
        {"task": "rebuild_slot_cache", "slot_id": slot["id"], "reason": "refresh"},
        {"task": "rebuild_threshold_cache", "reason": "sync"},
        {"task": "trigger_los_watchdog", "reason": "check"},
    ):
        r = api_client.post("/api/v1/platform/support/tasks/dispatch/", task_payload, **supp_sess_h, format="json")
        assert r.status_code == 202
