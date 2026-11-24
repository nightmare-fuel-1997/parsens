"""Tests for 3-role RBAC (owner > operator > viewer) and AccountRoleScope narrowing."""

from __future__ import annotations

import pytest

from apps.accounts.models import OrgMember
from apps.devices.models import SensorGroup, SensorSlot
from tests.conftest import auth_headers_for


@pytest.mark.django_db
def test_viewer_is_strictly_read_only_and_scoped_by_group_and_slot(api_client, org_factory, user_factory):
    org = org_factory("Mazandaran Gas")
    owner = user_factory(org=org, role="owner", username="owner_u")
    viewer = user_factory(org=org, role="viewer", username="viewer_u")

    grp_1 = SensorGroup.objects.create(org=org, name="District North")
    grp_2 = SensorGroup.objects.create(org=org, name="District South")
    slot_1 = SensorSlot.objects.create(org=org, group=grp_1, name="Engine Room 1")
    slot_2 = SensorSlot.objects.create(org=org, group=grp_2, name="Engine Room 2")
    slot_3 = SensorSlot.objects.create(org=org, group=grp_2, name="Engine Room 3")

    viewer_member = OrgMember.objects.get(org=org, user=viewer)
    owner_h = auth_headers_for(owner, org=org, roles=["owner"])
    viewer_h = auth_headers_for(viewer, org=org, roles=["viewer"])

    # Owner narrows viewer to grp_1 + individual slot_3
    rep_scopes = api_client.put(
        f"/api/v1/org/members/{viewer_member.id}/scopes/",
        {
            "scopes": [
                {"group_id": grp_1.id},
                {"slot_id": slot_3.id},
            ]
        },
        **owner_h,
        format="json",
    )
    assert rep_scopes.status_code == 200
    assert len(rep_scopes.json()["scopes"]) == 2

    # Viewer sees slot_1 (via grp_1) and slot_3 (direct), NEVER slot_2
    slots_res = api_client.get("/api/v1/slots/", **viewer_h)
    assert slots_res.status_code == 200
    assert {s["id"] for s in slots_res.json()} == {slot_1.id, slot_3.id}
    assert api_client.get(f"/api/v1/slots/{slot_2.id}/", **viewer_h).status_code == 404

    # Viewer cannot mutate anything
    assert api_client.post("/api/v1/groups/", {"name": "Blocked"}, **viewer_h, format="json").status_code == 403
    assert api_client.patch(f"/api/v1/slots/{slot_1.id}/", {"name": "Rename"}, **viewer_h, format="json").status_code == 403
    assert api_client.put(f"/api/v1/slots/{slot_1.id}/roc-config/", {"enabled": False}, **viewer_h, format="json").status_code == 403
    assert api_client.post("/api/v1/thresholds/", {"slot_id": slot_1.id, "metric_code": "temp", "max_value": 30}, **viewer_h, format="json").status_code == 403


@pytest.mark.django_db
def test_operator_can_configure_allowed_slots_but_cannot_manage_members_or_groups(api_client, org_factory, user_factory):
    org = org_factory("Tech Org")
    owner = user_factory(org=org, role="owner", username="org_owner")
    operator = user_factory(org=org, role="operator", username="org_op")

    slot_allowed = SensorSlot.objects.create(org=org, name="Cold Room A")
    slot_blocked = SensorSlot.objects.create(org=org, name="Cold Room B")

    op_member = OrgMember.objects.get(org=org, user=operator)
    owner_h = auth_headers_for(owner, org=org, roles=["owner"])
    op_h = auth_headers_for(operator, org=org, roles=["operator"])

    api_client.put(
        f"/api/v1/org/members/{op_member.id}/scopes/",
        {"scopes": [{"slot_id": slot_allowed.id}]},
        **owner_h,
        format="json",
    )

    # Operator can update allowed slot metadata + RoC config
    assert api_client.patch(
        f"/api/v1/slots/{slot_allowed.id}/",
        {"location_note": "Wall Sensor East"},
        **op_h,
        format="json",
    ).status_code == 200
    assert api_client.put(
        f"/api/v1/slots/{slot_allowed.id}/roc-config/",
        {"thresholds": {"temp": 1.2}},
        **op_h,
        format="json",
    ).status_code == 200

    # Operator cannot modify blocked slot, create groups, or invite members
    assert api_client.patch(f"/api/v1/slots/{slot_blocked.id}/", {"name": "X"}, **op_h, format="json").status_code == 404
    assert api_client.post("/api/v1/groups/", {"name": "NewGrp"}, **op_h, format="json").status_code == 403
    assert api_client.post("/api/v1/org/members/", {"username": "x", "role": "viewer"}, **op_h, format="json").status_code == 403

    # Owner cannot deactivate last active owner (409)
    owner_member = OrgMember.objects.get(org=org, user=owner)
    assert api_client.post(f"/api/v1/org/members/{owner_member.id}/deactivate/", **owner_h).status_code == 409
