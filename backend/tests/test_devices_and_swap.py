"""Tests for Groups/Slots CRUD, physical unit swap (`replace-unit`), history & photos."""

from __future__ import annotations

import pytest
from django.utils import timezone

from apps.devices.models import DeviceUnit, SensorGroup, SensorHardwareHistory, SensorSlot
from apps.mqtt_auth.models import MqttAclRule, MqttDeviceCredential
from apps.telemetry.models import SensorTelemetry
from tests.conftest import auth_headers_for


@pytest.mark.django_db
def test_factory_registration_and_slot_unit_swap_preserves_history(api_client, org_factory, user_factory, fake_mqtt):
    org = org_factory("Factory Swap Org")
    owner = user_factory(org=org, role="owner", username="swap_owner")
    hw_staff = user_factory(username="hw_eng", is_platform_staff=True, staff_role="hardware")
    admin_staff = user_factory(username="plat_admin", is_platform_staff=True, staff_role="admin")
    installer = user_factory(username="inst_eng", is_platform_staff=True, staff_role="installer")

    hw_h = auth_headers_for(hw_staff, org=org, roles=[], extra_claims={"is_platform_staff": True})
    admin_h = auth_headers_for(admin_staff, org=org, roles=[], extra_claims={"is_platform_staff": True})
    owner_h = auth_headers_for(owner, org=org, roles=["owner"])

    # Register two factory DeviceUnits
    r_u1 = api_client.post(
        "/api/v1/platform/devices/units/",
        {"unit_id": "SP-1001", "hardware_id": "STM32-AA01"},
        **hw_h,
        format="json",
    )
    assert r_u1.status_code == 201
    claim_u1 = r_u1.json()["claim_code"]

    r_u2 = api_client.post(
        "/api/v1/platform/devices/units/",
        {"unit_id": "SP-1002", "hardware_id": "STM32-AA02"},
        **hw_h,
        format="json",
    )
    assert r_u2.status_code == 201
    claim_u2 = r_u2.json()["claim_code"]

    # Create installation request -> hardware cannot review (403); admin approves (200) -> bind SP-1001
    req_res = api_client.post("/api/v1/provisioning/requests/", {"requested_slot_count": 1}, **owner_h, format="json")
    assert req_res.status_code == 201
    req_id = req_res.json()["id"]

    denied_rev = api_client.post(
        f"/api/v1/provisioning/requests/{req_id}/review/",
        {"decision": "approve", "installer_id": installer.id},
        **hw_h,
        format="json",
    )
    assert denied_rev.status_code == 403

    rev_res = api_client.post(
        f"/api/v1/provisioning/requests/{req_id}/review/",
        {"decision": "approve", "installer_id": installer.id},
        **admin_h,
        format="json",
    )
    assert rev_res.status_code == 200
    job_id = rev_res.json()["job"]["id"]

    inst_h = auth_headers_for(installer, org=org, roles=[], extra_claims={"is_platform_staff": True})
    sess_res = api_client.post(f"/api/v1/provisioning/jobs/{job_id}/session/", **inst_h, format="json")
    assert sess_res.status_code == 200
    inst_sess_h = {"HTTP_AUTHORIZATION": f"Bearer {sess_res.json()['access_token']}"}

    bind_res = api_client.post(
        f"/api/v1/provisioning/jobs/{job_id}/bind/",
        {"unit_id": "SP-1001", "claim_code": claim_u1, "slot_name": "Engine Room No 4"},
        **inst_sess_h,
        format="json",
    )
    assert bind_res.status_code == 200
    slot_id = bind_res.json()["slot_id"]

    # Attach historical telemetry on logical slot_id
    SensorTelemetry.objects.create(
        server_received_ts=timezone.now(),
        device_ts=timezone.now(),
        org=org,
        slot_id=slot_id,
        unit_id="SP-1001",
        metrics={"temp": 25.1, "humidity": 50.0},
    )

    # Hardware dies -> owner replaces SP-1001 with SP-1002 seamlessly
    swap = api_client.post(
        f"/api/v1/slots/{slot_id}/replace-unit/",
        {"new_unit_id": "SP-1002", "claim_code": claim_u2, "replace_reason": "damaged board"},
        **owner_h,
        format="json",
    )
    assert swap.status_code == 200
    assert swap.json()["old_unit_id"] == "SP-1001"
    assert swap.json()["new_unit_id"] == "SP-1002"
    assert swap.json()["published"] is True

    # Old unit retired + creds & ACLs revoked; new unit active with 7 ACLs
    old_u = DeviceUnit.objects.get(unit_id="SP-1001")
    new_u = DeviceUnit.objects.get(unit_id="SP-1002")
    assert old_u.state == "RETIRED"
    assert new_u.state == "BOUND"
    assert not MqttDeviceCredential.objects.get(device_id="SP-1001").is_active
    assert MqttAclRule.objects.filter(username="SP-1001").count() == 0
    assert MqttAclRule.objects.filter(username="SP-1002").count() == 7

    # Hardware history has 1 closed row + 1 active row; telemetry history intact
    hist = api_client.get(f"/api/v1/slots/{slot_id}/hardware-history/", **owner_h)
    assert hist.status_code == 200
    assert len(hist.json()) == 2
    assert SensorHardwareHistory.objects.filter(slot_id=slot_id, removed_at__isnull=True).count() == 1
    assert SensorTelemetry.objects.filter(org_id=org.org_id, slot_id=slot_id).count() == 1


@pytest.mark.django_db
def test_group_and_slot_409_delete_guards_and_photos(api_client, org_factory, user_factory):
    org = org_factory("Guard Org")
    owner = user_factory(org=org, role="owner")
    owner_h = auth_headers_for(owner, org=org, roles=["owner"])

    grp = api_client.post("/api/v1/groups/", {"name": "North Zone"}, **owner_h, format="json").json()
    slot = api_client.post(
        "/api/v1/slots/",
        {"name": "Slot 1", "group_id": grp["id"]},
        **owner_h,
        format="json",
    ).json()

    # Non-empty group returns 409 on DELETE
    assert api_client.delete(f"/api/v1/groups/{grp['id']}/", **owner_h).status_code == 409

    # Upload + delete photo on slot
    p_res = api_client.post(
        f"/api/v1/slots/{slot['id']}/photos/",
        {"file_url": "https://cdn.parsense.ir/demo.jpg", "is_primary": True},
        **owner_h,
        format="json",
    )
    assert p_res.status_code == 201
    photo_id = p_res.json()["id"]
    assert len(api_client.get(f"/api/v1/slots/{slot['id']}/photos/", **owner_h).json()) == 1
    assert api_client.delete(f"/api/v1/slots/{slot['id']}/photos/{photo_id}/", **owner_h).status_code == 204
    assert SensorSlot.objects.filter(org=org, pk=slot["id"]).exists()
    assert SensorGroup.objects.filter(org=org, pk=grp["id"]).exists()
