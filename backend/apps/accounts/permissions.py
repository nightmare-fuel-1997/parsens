"""RBAC choke point — role checks and SensorGroup/SensorSlot scope narrowing."""

from __future__ import annotations

from functools import wraps
from http import HTTPStatus

from django.db.models import Q
from django.http import JsonResponse

from apps.accounts.models import AccountRoleScope
from apps.devices.models import SensorGroup, SensorSlot
from apps.tenants.middleware import CLAIMS_ATTR


def _claims(request) -> dict:
    """Validated JWT claims — middleware stash first, DRF token payload second."""
    claims = getattr(request, CLAIMS_ATTR, None)
    if claims is not None:
        return claims
    auth = getattr(request, "auth", None)
    return getattr(auth, "payload", {}) if auth is not None else {}


def require_role(*roles):
    """Plain-Django RBAC decorator reading frozen token roles."""

    allowed = set(roles)

    def deco(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not (allowed & set(_claims(request).get("roles", []))):
                return JsonResponse({"error": "forbidden"}, status=HTTPStatus.FORBIDDEN)
            return view(request, *args, **kwargs)

        return wrapped

    return deco


class RequireRole:
    """DRF permission twin of require_role."""

    def __init__(self, *roles):
        self.roles = set(roles)

    def has_permission(self, request, view):
        return bool(self.roles & set(_claims(request).get("roles", [])))


def _resolve_scope_rows(user, org):
    if user is None or not getattr(user, "is_authenticated", False):
        return []
    return list(AccountRoleScope.objects.filter(user=user, org=org))


def scoped_groups(user, org):
    """SensorGroup queryset narrowed by AccountRoleScope; None = whole org."""
    rows = _resolve_scope_rows(user, org)
    if not rows:
        return None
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


def scoped_slots(user, org):
    """SensorSlot queryset narrowed by AccountRoleScope; None = whole org."""
    rows = _resolve_scope_rows(user, org)
    if not rows:
        return None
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


def allowed_slot_ids(user, org) -> set[int] | None:
    """Return set of allowed SensorSlot IDs for (user, org), or None if whole org."""
    qs = scoped_slots(user, org)
    if qs is None:
        return None
    return set(qs.values_list("id", flat=True))


def can_access_slot(user, org, slot_or_id) -> bool:
    """True if user is allowed to read/interact with `slot_or_id` in `org`."""
    slot_id = getattr(slot_or_id, "pk", slot_or_id)
    allowed = allowed_slot_ids(user, org)
    if allowed is None:
        return SensorSlot.objects.filter(org=org, pk=slot_id).exists()
    return int(slot_id) in allowed


def can_access_group(user, org, group_or_id) -> bool:
    """True if user is allowed to read/interact with `group_or_id` in `org`."""
    group_id = getattr(group_or_id, "pk", group_or_id)
    qs = scoped_groups(user, org)
    if qs is None:
        return SensorGroup.objects.filter(org=org, pk=group_id).exists()
    return qs.filter(pk=group_id).exists()
