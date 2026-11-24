"""Celery tasks for config convergence retry and command timeout sweeps."""

from __future__ import annotations

import logging

from celery import shared_task
from django.db.models import F
from django.utils import timezone

from apps.devices.models import SensorSlot
from apps.provisioning.models import DeviceCommand
from apps.provisioning.services import publish_desired_config_for_slot
from apps.tenants.context import admin_alias, tenant_context

logger = logging.getLogger(__name__)


@shared_task(name="provisioning.sweep_config_convergence")
def sweep_config_convergence() -> dict:
    """Re-publish retained `d/{unit_id}/cfg` for bound slots whose applied < desired."""
    alias = admin_alias()
    candidates = list(
        SensorSlot.objects.using(alias)
        .select_related("active_unit")
        .filter(
            active_unit__isnull=False,
            provisioning_status__in=["PENDING_INSTALLATION", "PROVISIONED"],
            active_unit__applied_config_version__lt=F("active_unit__desired_config_version"),
        )
        .order_by("id")[:100]
    )
    retried = 0
    published = 0
    for slot in candidates:
        retried += 1
        try:
            if publish_desired_config_for_slot(slot):
                published += 1
        except Exception:
            logger.exception("config convergence retry failed for slot=%s", slot.id)
    return {"checked": retried, "published": published}


@shared_task(name="provisioning.sweep_command_expiry")
def sweep_command_expiry() -> dict:
    """Mark overdue SENT/ACK DeviceCommands past `expires_at` as TIMED_OUT."""
    now = timezone.now()
    alias = admin_alias()
    overdue = list(
        DeviceCommand.objects.using(alias)
        .filter(status__in=["SENT", "ACK"], expires_at__lt=now)
        .values_list("command_id", "org_id")[:500]
    )
    if not overdue:
        return {"expired": 0}

    by_org: dict[str, list] = {}
    for cid, oid in overdue:
        by_org.setdefault(str(oid), []).append(cid)

    expired_count = 0
    for oid, cids in by_org.items():
        with tenant_context(oid):
            updated = DeviceCommand.objects.filter(
                command_id__in=cids, status__in=["SENT", "ACK"]
            ).update(status="TIMED_OUT", completed_at=now)
            expired_count += updated
    return {"expired": expired_count}
