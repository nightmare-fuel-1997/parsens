"""Signal handlers keeping Redis slot threshold caches synchronized post-commit."""

from __future__ import annotations

from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.alerts.services.thresholds import refresh_slot_threshold_cache


@receiver(post_save, sender="alerts.SlotThreshold")
def on_slot_threshold_saved(sender, instance, **kwargs):
    slot_id = instance.slot_id
    org_id = str(instance.org_id)
    transaction.on_commit(lambda: refresh_slot_threshold_cache(slot_id, org_id))


@receiver(post_delete, sender="alerts.SlotThreshold")
def on_slot_threshold_deleted(sender, instance, **kwargs):
    slot_id = instance.slot_id
    org_id = str(instance.org_id)
    transaction.on_commit(lambda: refresh_slot_threshold_cache(slot_id, org_id))
