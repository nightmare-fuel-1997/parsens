"""MaintenanceMute evaluation (explicitly bypassed by Velocity emergencies)."""

from __future__ import annotations

from django.db.models import Q
from django.utils import timezone

from apps.alerts.models import MaintenanceMute


def is_slot_muted(org_id: str, slot_id: int, *, group_id: int | None = None, at_dt=None) -> bool:
    """Return True if an active MaintenanceMute covers this slot, group, or org."""
    now = at_dt or timezone.now()
    scope_q = Q(group__isnull=True, slot__isnull=True) | Q(slot_id=slot_id)
    if group_id is not None:
        scope_q |= Q(group_id=group_id)
    return MaintenanceMute.objects.filter(
        org_id=org_id,
        starts_at__lte=now,
        ends_at__gte=now,
    ).filter(scope_q).exists()
