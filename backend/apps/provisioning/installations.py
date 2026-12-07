"""Installer onboarding workflow: request approval, job assignment, 15m session & unit binding."""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from apps.accounts.session_tokens import SESSION_TTL_SEC, issue_scoped_session
from apps.auditing.models import AccountActivityLog, PlatformAuditLog
from apps.devices.cache import invalidate_slot_caches
from apps.devices.models import (
    DeviceUnit,
    SensorGroup,
    SensorHardwareHistory,
    SensorSlot,
)
from apps.mqtt_auth.services import sync_unit_acls, verify_password
from apps.provisioning.models import InstallationJob, InstallationRequest
from apps.provisioning.services import ProvisioningConflictError, publish_desired_config_for_slot
from apps.tenants.context import tenant_context


def approve_installation_request(
    req_obj: InstallationRequest,
    *,
    reviewer,
    installer_user,
    notes: str = "",
) -> InstallationJob:
    """Platform staff approves an org's request and assigns an installer job."""
    if req_obj.status != "PENDING":
        raise ProvisioningConflictError(f"cannot approve request in status {req_obj.status}")
    if not getattr(installer_user, "is_platform_staff", False) and not getattr(
        installer_user, "is_superuser", False
    ):
        raise ProvisioningConflictError("assigned_installer must be platform staff")

    now = timezone.now()
    with transaction.atomic(), tenant_context(req_obj.org_id):
        req_obj = InstallationRequest.objects.select_for_update().get(pk=req_obj.pk)
        req_obj.status = "APPROVED"
        req_obj.reviewed_by = reviewer
        req_obj.reviewed_at = now
        req_obj.save(update_fields=["status", "reviewed_by", "reviewed_at"])

        job = InstallationJob.objects.create(
            org=req_obj.org,
            request=req_obj,
            assigned_installer=installer_user,
            status="ASSIGNED",
            notes=notes or None,
        )
        AccountActivityLog.objects.create(
            actor=reviewer,
            org=req_obj.org,
            action="INSTALLATION_REQUEST_APPROVED",
            details={"request_id": req_obj.id, "job_id": job.id, "installer_id": installer_user.id},
        )
        PlatformAuditLog.objects.create(
            actor=reviewer,
            action="INSTALLATION_JOB_CREATED",
            target_type="installation_job",
            target_id=str(job.id),
            details={"org_id": str(req_obj.org_id), "installer_id": installer_user.id},
        )
    return job


def reject_installation_request(
    req_obj: InstallationRequest,
    *,
    reviewer,
    reason: str,
) -> InstallationRequest:
    if req_obj.status != "PENDING":
        raise ProvisioningConflictError(f"cannot reject request in status {req_obj.status}")
    now = timezone.now()
    with transaction.atomic(), tenant_context(req_obj.org_id):
        req_obj = InstallationRequest.objects.select_for_update().get(pk=req_obj.pk)
        req_obj.status = "REJECTED"
        req_obj.reviewed_by = reviewer
        req_obj.reviewed_at = now
        req_obj.rejection_reason = reason
        req_obj.save(update_fields=["status", "reviewed_by", "reviewed_at", "rejection_reason"])
        AccountActivityLog.objects.create(
            actor=reviewer,
            org=req_obj.org,
            action="INSTALLATION_REQUEST_REJECTED",
            details={"request_id": req_obj.id, "reason": reason},
        )
    return req_obj


def open_installer_session(
    job: InstallationJob,
    *,
    installer_user,
    ip_address: str | None = None,
) -> dict:
    """Mint a 15-minute `installer_session` token scoped to the job's org."""
    if job.status in {"COMPLETED", "CANCELLED"}:
        raise ProvisioningConflictError(f"cannot open session for job in status {job.status}")

    with transaction.atomic(), tenant_context(job.org_id):
        job = InstallationJob.objects.select_for_update().get(pk=job.pk)
        if job.status == "ASSIGNED":
            job.status = "IN_PROGRESS"
            job.save(update_fields=["status"])

        token = issue_scoped_session(
            installer_user,
            org_id=job.org_id,
            kind="installer",
            extra_claims={"job_id": job.id},
        )
        AccountActivityLog.objects.create(
            actor=installer_user,
            org=job.org,
            action="INSTALLER_SESSION_OPENED",
            ip_address=ip_address,
            details={"job_id": job.id},
        )
    return {
        "access_token": str(token),
        "org_id": str(job.org_id),
        "job_id": job.id,
        "expires_in_sec": SESSION_TTL_SEC,
    }


def bind_unit_to_slot(
    job: InstallationJob,
    *,
    installer_user,
    unit_id: str,
    claim_code: str,
    slot_id: int | None = None,
    slot_name: str | None = None,
    group_id: int | None = None,
    location_note: str | None = None,
) -> tuple[SensorSlot, bool]:
    """Claim a factory DeviceUnit using its QR claim_code and bind to a SensorSlot."""
    if job.status not in {"ASSIGNED", "IN_PROGRESS"}:
        raise ProvisioningConflictError(f"cannot bind units on job in status {job.status}")

    now = timezone.now()
    org_id = str(job.org_id)

    with transaction.atomic(), tenant_context(org_id):
        job = InstallationJob.objects.select_for_update().get(pk=job.pk)
        if job.status not in {"ASSIGNED", "IN_PROGRESS"}:
            raise ProvisioningConflictError(f"cannot bind units on job in status {job.status}")

        slot = None
        if slot_id is not None:
            slot = SensorSlot.objects.select_for_update().filter(org_id=org_id, pk=slot_id).first()
            if slot is None:
                raise LookupError("target slot not found in job org")
            if slot.provisioning_status in {"SUSPENDED", "DECOMMISSIONED"}:
                raise ProvisioningConflictError(
                    f"cannot bind unit on {slot.provisioning_status} slot"
                )
            if slot.active_unit_id is not None:
                raise ProvisioningConflictError("target slot already has an active unit; use replace-unit")

        unit = DeviceUnit.objects.select_for_update().filter(unit_id=unit_id.strip()).first()
        if unit is None:
            raise LookupError("unit_id not found")
        if unit.state != "REGISTERED":
            raise ProvisioningConflictError(f"unit {unit.unit_id} is in state {unit.state}")
        if not unit.claim_code_hash or not verify_password(claim_code.strip(), unit.claim_code_hash):
            raise PermissionError("invalid claim_code")

        if slot is None:
            name = (slot_name or "").strip()
            if not name:
                raise ValueError("slot_name is required when slot_id is omitted")
            if SensorSlot.objects.filter(org_id=org_id, name=name).exists():
                raise ProvisioningConflictError("slot with this name already exists in org")
            group = None
            if group_id is not None:
                group = SensorGroup.objects.filter(org_id=org_id, pk=group_id).first()
                if group is None:
                    raise ValueError("group_id not found in org")
            slot = SensorSlot.objects.create(
                org_id=org_id,
                group=group,
                name=name,
                location_note=(location_note or "").strip() or None,
                provisioning_status="PENDING_INSTALLATION",
                created_by=installer_user,
            )

        unit.state = "BOUND"
        unit.claimed_at = now
        unit.bound_at = now
        unit.claim_code_hash = None
        unit.desired_config_version += 1
        unit.applied_config_version = 0
        unit.save(
            update_fields=[
                "state",
                "claimed_at",
                "bound_at",
                "claim_code_hash",
                "desired_config_version",
                "applied_config_version",
            ]
        )

        slot.active_unit = unit
        slot.provisioning_status = "PENDING_INSTALLATION"
        slot.save(update_fields=["active_unit", "provisioning_status"])

        SensorHardwareHistory.objects.create(
            org_id=org_id,
            slot=slot,
            unit=unit,
            hardware_id=unit.hardware_id,
            installed_at=now,
            installed_by=installer_user,
            replace_reason=f"installation_job:{job.id}",
        )

        sync_unit_acls(unit.unit_id, org_id=org_id)

        if job.status == "ASSIGNED":
            job.status = "IN_PROGRESS"
        job.slots_bound_count += 1
        job.save(update_fields=["status", "slots_bound_count"])

        AccountActivityLog.objects.create(
            actor=installer_user,
            org_id=org_id,
            group_id=slot.group_id,
            slot=slot,
            action="UNIT_BOUND_BY_INSTALLER",
            details={"job_id": job.id, "unit_id": unit.unit_id},
        )
        PlatformAuditLog.objects.create(
            actor=installer_user,
            action="UNIT_BOUND_BY_INSTALLER",
            target_type="device_unit",
            target_id=unit.unit_id,
            details={"org_id": org_id, "slot_id": slot.id, "job_id": job.id},
        )

    invalidate_slot_caches(slot_id=slot.id, org_id=org_id, unit_id=unit.unit_id)
    slot = SensorSlot.objects.select_related("active_unit", "group").get(pk=slot.pk)
    published = publish_desired_config_for_slot(slot)
    return slot, published


def submit_installation_job(
    job: InstallationJob,
    *,
    installer_user,
    notes: str = "",
) -> InstallationJob:
    if job.status not in {"ASSIGNED", "IN_PROGRESS"}:
        raise ProvisioningConflictError(f"cannot submit job in status {job.status}")
    now = timezone.now()
    with transaction.atomic(), tenant_context(job.org_id):
        job.status = "COMPLETED"
        job.completed_at = now
        if notes:
            job.notes = notes
        job.save(update_fields=["status", "completed_at", "notes"])
        if job.request_id:
            InstallationRequest.objects.filter(pk=job.request_id, status="APPROVED").update(
                status="COMPLETED"
            )
        AccountActivityLog.objects.create(
            actor=installer_user,
            org=job.org,
            action="INSTALLATION_JOB_COMPLETED",
            details={"job_id": job.id, "slots_bound_count": job.slots_bound_count},
        )
    return job
