"""Alert recipient resolution respecting AccountRoleScope & AlertSubscription."""

from __future__ import annotations

from apps.accounts.models import AccountRoleScope, OrgMember
from apps.alerts.models import AlertSubscription
from apps.devices.models import SensorSlot

SEVERITY_RANK = {"WARNING": 1, "CRITICAL": 2, "EMERGENCY": 3}


def resolve_recipients_for_alert(
    org_id: str,
    slot_id: int,
    *,
    severity: str,
    tier: int = 1,
    group_id: int | None = None,
) -> list[dict]:
    """Return list of `{user_id, email, phone_number, role, channels}` for allowed recipients."""
    members = list(
        OrgMember.objects.select_related("user")
        .filter(org_id=org_id, is_active=True, user__is_active=True)
        .order_by("id")
    )
    if not members:
        return []

    slot_row = SensorSlot.objects.filter(org_id=org_id, pk=slot_id).values("id", "group_id").first()
    slot_exists = slot_row is not None
    effective_group_id = group_id if group_id is not None else (slot_row["group_id"] if slot_row else None)

    member_user_ids = [m.user_id for m in members]
    scope_by_user: dict[int, list[AccountRoleScope]] = {}
    for sc in AccountRoleScope.objects.filter(org_id=org_id, user_id__in=member_user_ids):
        scope_by_user.setdefault(sc.user_id, []).append(sc)

    subs = list(AlertSubscription.objects.filter(org_id=org_id).order_by("-id"))
    subs_by_user: dict[int, list[AlertSubscription]] = {}
    for s in subs:
        subs_by_user.setdefault(s.user_id, []).append(s)

    alert_rank = SEVERITY_RANK.get(severity, 2)
    recipients: list[dict] = []

    for member in members:
        user = member.user
        # Tenant Role Scope Isolation: scoped users never receive alerts outside their slots.
        if member.role != "owner":
            if not slot_exists:
                continue
            user_scopes = scope_by_user.get(user.id)
            if user_scopes and not any(
                (sc.group_id is None and sc.slot_id is None)
                or sc.slot_id == slot_id
                or (effective_group_id is not None and sc.group_id == effective_group_id)
                for sc in user_scopes
            ):
                continue

        # Tier 3 escalation always forces notification to all active Owners.
        if tier >= 3 and member.role == "owner":
            recipients.append(
                {
                    "user_id": user.id,
                    "email": user.email,
                    "phone_number": user.phone_number,
                    "role": member.role,
                    "channels": ["in_app", "sms"],
                }
            )
            continue

        user_subs = subs_by_user.get(user.id)
        channels = ["in_app", "sms"]
        matched = True
        if user_subs:
            matching = [
                sub
                for sub in user_subs
                if (
                    (sub.slot_id is None and sub.group_id is None)
                    or sub.slot_id == slot_id
                    or (group_id is not None and sub.group_id == group_id)
                )
            ]
            if not matching:
                matched = False
            else:
                matching.sort(
                    key=lambda sub: (
                        2
                        if sub.slot_id == slot_id
                        else (1 if (group_id is not None and sub.group_id == group_id) else 0),
                        sub.id,
                    ),
                    reverse=True,
                )
                best = matching[0]
                if not best.is_enabled or alert_rank < SEVERITY_RANK.get(best.min_severity, 1):
                    matched = False
                else:
                    channels = list(best.channels or ["in_app"])

        if matched:
            recipients.append(
                {
                    "user_id": user.id,
                    "email": user.email,
                    "phone_number": user.phone_number,
                    "role": member.role,
                    "channels": channels,
                }
            )

    return recipients
