"""Django signal handlers for SensorSlot and DeviceUnit post-commit cache invalidation."""

from __future__ import annotations

from django.db import transaction
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from apps.devices.cache import invalidate_slot_caches


def schedule_slot_invalidation(
    slot_id: int | str | None,
    org_id: str | None,
    unit_id: str | None,
) -> None:
    """Deduplicate and schedule post-commit cache invalidation."""
    if not slot_id and not unit_id:
        return

    s_id = str(slot_id) if slot_id is not None else None
    o_id = str(org_id) if org_id is not None else None
    u_id = str(unit_id) if unit_id else None

    conn = transaction.get_connection()
    if conn.in_atomic_block:
        for item in conn.run_on_commit:
            cb = item[1]
            if getattr(cb, "_parsense_invalidation", None) == (s_id, o_id, u_id):
                return

    def _do_invalidate():
        invalidate_slot_caches(slot_id=s_id, org_id=o_id, unit_id=u_id)

    _do_invalidate._parsense_invalidation = (s_id, o_id, u_id)
    transaction.on_commit(_do_invalidate)


@receiver(pre_save, sender="devices.SensorSlot")
def on_sensor_slot_pre_save(sender, instance, **kwargs):
    """Capture the previous active_unit_id so unit swaps invalidate both old & new keys."""
    if instance.pk is not None:
        instance._prev_active_unit_id = (
            sender.objects.filter(pk=instance.pk).values_list("active_unit_id", flat=True).first()
        )
    else:
        instance._prev_active_unit_id = None


@receiver(post_save, sender="devices.SensorSlot")
def on_sensor_slot_post_save(sender, instance, **kwargs):
    slot_id = getattr(instance, "pk", None)
    org_id = getattr(instance, "org_id", None)
    unit_id = getattr(instance, "active_unit_id", None)
    schedule_slot_invalidation(slot_id, org_id, unit_id)

    prev_unit_id = getattr(instance, "_prev_active_unit_id", None)
    if prev_unit_id and prev_unit_id != unit_id:
        schedule_slot_invalidation(slot_id, org_id, prev_unit_id)


@receiver(post_delete, sender="devices.SensorSlot")
def on_sensor_slot_post_delete(sender, instance, **kwargs):
    schedule_slot_invalidation(
        getattr(instance, "pk", None),
        getattr(instance, "org_id", None),
        getattr(instance, "active_unit_id", None),
    )


@receiver(post_save, sender="devices.DeviceUnit")
def on_device_unit_post_save(sender, instance, **kwargs):
    schedule_slot_invalidation(None, None, getattr(instance, "unit_id", None))
