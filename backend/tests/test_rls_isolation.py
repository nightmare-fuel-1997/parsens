"""Tenant isolation (RLS + SensorTelemetry C-11 + SensorSlot org immutability) tests."""

from __future__ import annotations

import pytest
from django.utils import timezone

from apps.devices.models import SensorGroup, SensorSlot
from apps.telemetry.models import SensorTelemetry, UnscopedTelemetryQueryError
from tests.conftest import auth_headers_for


@pytest.mark.django_db
def test_sensor_telemetry_blocks_unscoped_default_queries(org_factory):
    org_a = org_factory("Org Alpha")
    slot = SensorSlot.objects.create(org=org_a, name="Engine Room 1")
    SensorTelemetry.objects.create(
        server_received_ts=timezone.now(),
        device_ts=timezone.now(),
        org=org_a,
        slot=slot,
        metrics={"temp": 23.4, "humidity": 52.0},
    )

    with pytest.raises(UnscopedTelemetryQueryError):
        SensorTelemetry.objects.count()

    with pytest.raises(UnscopedTelemetryQueryError):
        SensorTelemetry.objects.create(device_ts=timezone.now(), slot=slot, metrics={"temp": 20.0})

    assert SensorTelemetry.objects.filter(org_id=org_a.org_id).count() == 1


@pytest.mark.django_db
def test_cross_org_http_isolation_for_groups_and_slots(api_client, org_factory, user_factory):
    org_a = org_factory("Mazandaran Gas")
    org_b = org_factory("Gilan Power")
    user_a = user_factory(org=org_a, role="owner", email="a@parsense.ir")
    user_b = user_factory(org=org_b, role="owner", email="b@parsense.ir")

    grp_a = SensorGroup.objects.create(org=org_a, name="Station A")
    slot_a = SensorSlot.objects.create(org=org_a, group=grp_a, name="Boiler 4")
    slot_b = SensorSlot.objects.create(org=org_b, name="Turbine 1")

    headers_b = auth_headers_for(user_b, org=org_b, roles=["owner"])
    res_slots = api_client.get("/api/v1/slots/", **headers_b)
    assert res_slots.status_code == 200
    assert [s["id"] for s in res_slots.json()] == [slot_b.id]

    # Cross-org access to Org Alpha's slot returns 404 (no existence oracle)
    assert api_client.get(f"/api/v1/slots/{slot_a.id}/", **headers_b).status_code == 404
    assert api_client.get(f"/api/v1/groups/{grp_a.id}/", **headers_b).status_code == 404

    headers_a = auth_headers_for(user_a, org=org_a, roles=["owner"])
    assert api_client.get(f"/api/v1/slots/{slot_a.id}/", **headers_a).status_code == 200


@pytest.mark.django_db
def test_sensor_slot_org_is_immutable(org_factory):
    org_a = org_factory("Org A")
    org_b = org_factory("Org B")
    slot = SensorSlot.objects.create(org=org_a, name="Immutable Slot")

    slot.org = org_b
    with pytest.raises(ValueError, match="immutable"):
        slot.save()


@pytest.mark.django_db
def test_postgresql_non_superuser_parsense_app_force_rls(org_factory):
    from django.db import DatabaseError, connection, transaction

    if connection.vendor != "postgresql":
        pytest.skip("PostgreSQL FORCE RLS role check runs on Postgres only")

    from apps.telemetry.models import MetricHourlyAggregate
    from apps.tenants.context import tenant_context
    from apps.tenants.models import Organization

    org_a = org_factory("RLS Force Alpha")
    org_b = org_factory("RLS Force Beta")
    slot_a = SensorSlot.objects.create(org=org_a, name="Slot Alpha")
    slot_b = SensorSlot.objects.create(org=org_b, name="Slot Beta")
    now_hr = timezone.now().replace(minute=0, second=0, microsecond=0)
    MetricHourlyAggregate.objects.create(
        bucket_hr=now_hr,
        org_id=org_a.org_id,
        slot_id=slot_a.id,
        metric_id="temp",
        avg_val=20.0,
        min_val=19.0,
        max_val=21.0,
        stddev_val=0.5,
        sample_count=5,
    )
    MetricHourlyAggregate.objects.create(
        bucket_hr=now_hr,
        org_id=org_b.org_id,
        slot_id=slot_b.id,
        metric_id="temp",
        avg_val=25.0,
        min_val=24.0,
        max_val=26.0,
        stddev_val=0.5,
        sample_count=5,
    )

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL ROLE parsense_app")
            cursor.execute(
                "SELECT current_user, r.rolsuper, r.rolbypassrls "
                "FROM pg_roles r WHERE r.rolname = current_user"
            )
            role_name, is_super, is_bypass = cursor.fetchone()
            assert role_name == "parsense_app"
            assert is_super is False
            assert is_bypass is False

            # Outside tenant_context -> 0 visible rows across FORCE-RLS tables & aggregates
            cursor.execute("SELECT set_config('app.current_org_id', '', true)")
            assert Organization.objects.count() == 0
            assert SensorSlot.objects.count() == 0
            assert MetricHourlyAggregate.objects.count() == 0

        # Inside tenant_context(org_a) -> only org_a rows visible; cross-org write blocked
        with tenant_context(org_a.org_id):
            assert list(SensorSlot.objects.values_list("name", flat=True)) == ["Slot Alpha"]
            assert list(MetricHourlyAggregate.objects.values_list("slot_id", flat=True)) == [slot_a.id]
            with pytest.raises(DatabaseError):
                with transaction.atomic():
                    SensorSlot.objects.create(org=org_b, name="CrossTenantLeak")

        with connection.cursor() as cursor:
            cursor.execute("RESET ROLE")
