"""Devices & Factory Inventory URLs (mounted at api/v1/)."""

from django.urls import path

from apps.devices.api_slots import (
    group_detail,
    groups_collection,
    slot_detail,
    slot_hardware_history,
    slot_photo_delete,
    slot_photos,
    slot_replace_unit,
    slot_roc_config,
    slots_collection,
)
from apps.devices.api_units import (
    unit_claim_code,
    unit_collection,
    unit_credential,
    unit_retire,
)

app_name = "devices"

urlpatterns = [
    # Organization SensorGroups
    path("groups/", groups_collection, name="groups-collection"),
    path("groups/<int:group_id>/", group_detail, name="group-detail"),
    # Organization SensorSlots
    path("slots/", slots_collection, name="slots-collection"),
    path("slots/<int:slot_id>/", slot_detail, name="slot-detail"),
    path("slots/<int:slot_id>/roc-config/", slot_roc_config, name="slot-roc-config"),
    path("slots/<int:slot_id>/hardware-history/", slot_hardware_history, name="slot-hw-history"),
    path("slots/<int:slot_id>/replace-unit/", slot_replace_unit, name="slot-replace-unit"),
    path("slots/<int:slot_id>/photos/", slot_photos, name="slot-photos"),
    path("slots/<int:slot_id>/photos/<int:photo_id>/", slot_photo_delete, name="slot-photo-delete"),
    # Platform Hardware Team org-less factory inventory
    path("platform/devices/units/", unit_collection, name="platform-units"),
    path("platform/devices/units/<str:unit_id>/credential/", unit_credential, name="platform-unit-credential"),
    path("platform/devices/units/<str:unit_id>/claim-code/", unit_claim_code, name="platform-unit-claim-code"),
    path("platform/devices/units/<str:unit_id>/retire/", unit_retire, name="platform-unit-retire"),
]
