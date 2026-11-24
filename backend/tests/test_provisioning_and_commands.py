"""Tests for installation workflow, config convergence (`rep`), and `DIAG`/`REBOOT` commands."""

from __future__ import annotations

import uuid

import pytest
from django.utils import timezone

from apps.devices.models import DeviceUnit, SensorSlot
from apps.mqtt_auth.services import hash_password
from apps.provisioning.models import DeviceCommand
from apps.provisioning.services import handle_command_ack, handle_reported_message
from apps.provisioning.tasks import sweep_command_expiry, sweep_config_convergence
from tests.conftest import auth_headers_for


@pytest.mark.django_db
def test_non_self_service_bind_convergence_and_diag_ack(api_client, org_factory, user_factory, fake_mqtt):
    org = org_factory("B2B Prov Org")
    owner = user_factory(org=org, role="owner", username="prov_owner")
    operator = user_factory(org=org, role="operator", username="prov_op")
    viewer = user_factory(org=org, role="viewer", username="prov_viewer")
    installer = user_factory(username="field_installer", is_platform_staff=True, staff_role="installer")
    admin = user_factory(username="plat_admin", is_platform_staff=True, staff_role="admin")

    unit = DeviceUnit.objects.create(
        unit_id="SP-3001",
        hardware_id="HW-3001",
        claim_code_hash=hash_password("CLAIM999"),
        state="REGISTERED",
        desired_config_version=1,
    )

    owner_h = auth_headers_for(owner, org=org, roles=["owner"])
    op_h = auth_headers_for(operator, org=org, roles=["operator"])
    viewer_h = auth_headers_for(viewer, org=org, roles=["viewer"])
    admin_h = auth_headers_for(admin, org=org, roles=[], extra_claims={"is_platform_staff": True})
    inst_h = auth_headers_for(installer, org=org, roles=[], extra_claims={"is_platform_staff": True})

    # Owner submits installation request
    req = api_client.post("/api/v1/provisioning/requests/", {"requested_slot_count": 1}, **owner_h, format="json")
    assert req.status_code == 201
    req_id = req.json()["id"]

    # Owner cannot directly open installer session (no self-service!)
    rev = api_client.post(
        f"/api/v1/provisioning/requests/{req_id}/review/",
        {"decision": "approve", "installer_id": installer.id},
        **admin_h,
        format="json",
    )
    job_id = rev.json()["job"]["id"]
    assert api_client.post(f"/api/v1/provisioning/jobs/{job_id}/session/", **owner_h).status_code == 403

    sess = api_client.post(f"/api/v1/provisioning/jobs/{job_id}/session/", **inst_h)
    assert sess.status_code == 200
    inst_sess_h = {"HTTP_AUTHORIZATION": f"Bearer {sess.json()['access_token']}"}

    # Wrong claim_code rejected (403)
    bad_bind = api_client.post(
        f"/api/v1/provisioning/jobs/{job_id}/bind/",
        {"unit_id": "SP-3001", "claim_code": "WRONG", "slot_name": "Pump House"},
        **inst_sess_h,
        format="json",
    )
    assert bad_bind.status_code == 403

    bind = api_client.post(
        f"/api/v1/provisioning/jobs/{job_id}/bind/",
        {"unit_id": "SP-3001", "claim_code": "CLAIM999", "slot_name": "Pump House"},
        **inst_sess_h,
        format="json",
    )
    assert bind.status_code == 200
    slot_id = bind.json()["slot_id"]
    assert bind.json()["provisioning_status"] == "PENDING_INSTALLATION"

    sub = api_client.post(f"/api/v1/provisioning/jobs/{job_id}/submit/", {"notes": "ok"}, **inst_sess_h, format="json")
    assert sub.status_code == 200
    assert sub.json()["status"] == "COMPLETED"

    # Convergence sweep retries desired cfg while applied < desired
    sweep_res = sweep_config_convergence()
    assert sweep_res["published"] >= 1

    # Device reports APPLIED -> auto-promotes slot to PROVISIONED
    unit.refresh_from_db()
    rep = handle_reported_message("SP-3001", {"v": 1, "uid": "SP-3001", "cv": unit.desired_config_version, "st": "APPLIED"})
    assert rep["promoted"] is True
    assert SensorSlot.objects.get(pk=slot_id).provisioning_status == "PROVISIONED"

    # Operator triggers on-demand DIAG + REBOOT; viewer is blocked
    assert api_client.post(f"/api/v1/slots/{slot_id}/diagnostics/", **viewer_h).status_code == 403
    diag = api_client.post(f"/api/v1/slots/{slot_id}/diagnostics/", **op_h)
    assert diag.status_code == 202
    cid = diag.json()["command_id"]

    handle_command_ack("SP-3001", {"v": 1, "uid": "SP-3001", "cid": cid, "st": "ACK", "res": {}})
    handle_command_ack(
        "SP-3001",
        {
            "v": 1,
            "uid": "SP-3001",
            "cid": cid,
            "st": "SUCCESS",
            "res": {"rssi": -62, "csq": 24, "up": 3600, "fw": "1.0.5", "ram": 15000, "sens_ok": True},
        },
    )
    diag_get = api_client.get(f"/api/v1/slots/{slot_id}/diagnostics/", **viewer_h)
    assert diag_get.status_code == 200
    assert diag_get.json()["last_diag"]["rssi"] == -62
    assert diag_get.json()["fw_version"] == "1.0.5"

    # Suspend & resume slot
    assert api_client.post(f"/api/v1/slots/{slot_id}/suspend/", {"reason": "maint"}, **owner_h, format="json").json()["provisioning_status"] == "SUSPENDED"
    assert api_client.post(f"/api/v1/slots/{slot_id}/resume/", {"reason": "done"}, **owner_h, format="json").json()["provisioning_status"] == "PROVISIONED"

    # Overdue command expires cleanly via sweep_command_expiry
    expired_cmd = DeviceCommand.objects.create(
        org=org,
        slot_id=slot_id,
        unit=unit,
        action="REBOOT",
        expires_at=timezone.now() - timezone.timedelta(seconds=30),
    )
    sweep_command_expiry()
    expired_cmd.refresh_from_db()
    assert expired_cmd.status == "TIMED_OUT"
    assert uuid.UUID(cid)
