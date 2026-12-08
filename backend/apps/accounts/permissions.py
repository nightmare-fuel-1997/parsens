"""RBAC choke point — role checks and SensorGroup/SensorSlot scope narrowing."""

from __future__ import annotations

from django.db.models import Q

from apps.accounts.models import ORG_ROLE_RANK, AccountRoleScope
from apps.devices.models import SensorGroup, SensorSlot
from apps.tenants.middleware import CLAIMS_ATTR


def _claims(request) -> dict:
    """Validated JWT claims — middleware stash first, DRF token payload second."""
    claims = getattr(request, CLAIMS_ATTR, None)
    if claims is not None:
        return claims
    auth = getattr(request, "auth", None)
    return getattr(auth, "payload", {}) if auth is not None else {}


def _resolve_scope_rows(user, org):
    if user is None or not getattr(user, "is_authenticated", False):
        return []
    return list(AccountRoleScope.objects.filter(user=user, org=org))


def _filter_rows_by_role(rows: list, min_role: str | None) -> list:
    if min_role is None:
        return rows
    req_rank = ORG_ROLE_RANK.get(min_role, 0)
    return [row for row in rows if ORG_ROLE_RANK.get(getattr(row, "role", "viewer"), 0) >= req_rank]


def scoped_groups(user, org, *, min_role: str | None = None):
    """SensorGroup queryset narrowed by AccountRoleScope; None = whole org."""
    if user is None or not getattr(user, "is_authenticated", False):
        return SensorGroup.objects.none()
    rows = _resolve_scope_rows(user, org)
    if not rows:
        return None
    rows = _filter_rows_by_role(rows, min_role)
    if not rows:
        return SensorGroup.objects.none()
    group_ids: set[int] = set()
    slot_ids: set[int] = set()
    for row in rows:
        if row.group_id is None and row.slot_id is None:
            return None  # Explicit whole-org scope row
        if row.group_id is not None:
            group_ids.add(row.group_id)
        if row.slot_id is not None:
            slot_ids.add(row.slot_id)
    if slot_ids:
        parent_groups = SensorSlot.objects.filter(
            org=org, pk__in=slot_ids, group_id__isnull=False
        ).values_list("group_id", flat=True)
        group_ids.update(parent_groups)
    return SensorGroup.objects.filter(org=org, pk__in=group_ids)


def scoped_slots(user, org, *, min_role: str | None = None):
    """SensorSlot queryset narrowed by AccountRoleScope; None = whole org."""
    if user is None or not getattr(user, "is_authenticated", False):
        return SensorSlot.objects.none()
    rows = _resolve_scope_rows(user, org)
    if not rows:
        return None
    rows = _filter_rows_by_role(rows, min_role)
    if not rows:
        return SensorSlot.objects.none()
    combined = Q()
    has_constraint = False
    for row in rows:
        if row.group_id is None and row.slot_id is None:
            return None  # Whole org row
        if row.slot_id is not None:
            combined |= Q(pk=row.slot_id)
            has_constraint = True
        elif row.group_id is not None:
            combined |= Q(group_id=row.group_id)
            has_constraint = True
    if not has_constraint:
        return None
    return SensorSlot.objects.filter(org=org).filter(combined)


def allowed_slot_ids(user, org, *, min_role: str | None = None) -> set[int] | None:
    """Return set of allowed SensorSlot IDs for (user, org), or None if whole org."""
    qs = scoped_slots(user, org, min_role=min_role)
    if qs is None:
        return None
    return set(qs.values_list("id", flat=True))


def can_access_slot(user, org, slot_or_id, *, min_role: str | None = None) -> bool:
    """True if user is allowed to read/interact with `slot_or_id` in `org`."""
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    slot_id = getattr(slot_or_id, "pk", slot_or_id)
    allowed = allowed_slot_ids(user, org, min_role=min_role)
    if allowed is None:
        return SensorSlot.objects.filter(org=org, pk=slot_id).exists()
    return int(slot_id) in allowed


def can_access_group(user, org, group_or_id, *, min_role: str | None = None) -> bool:
    """True if user is allowed to read/interact with `group_or_id` in `org`."""
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    group_id = getattr(group_or_id, "pk", group_or_id)
    qs = scoped_groups(user, org, min_role=min_role)
    if qs is None:
        return SensorGroup.objects.filter(org=org, pk=group_id).exists()
    return qs.filter(pk=group_id).exists()
