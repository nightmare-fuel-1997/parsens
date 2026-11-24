"""Provisioning, Installation Job & DeviceCommand URLs (mounted at api/v1/)."""

from django.urls import path

from apps.provisioning.api import (
    installation_jobs_list,
    installation_requests,
    installer_job_bind,
    installer_job_session,
    installer_job_submit,
    review_installation_request,
    slot_commands,
    slot_desired_config,
    slot_diagnostics,
    slot_reboot,
    slot_resume,
    slot_suspend,
)

app_name = "provisioning"

urlpatterns = [
    path("provisioning/requests/", installation_requests, name="installation-requests"),
    path(
        "provisioning/requests/<int:request_id>/review/",
        review_installation_request,
        name="installation-request-review",
    ),
    path("provisioning/jobs/", installation_jobs_list, name="installation-jobs"),
    path("provisioning/jobs/<int:job_id>/session/", installer_job_session, name="installer-job-session"),
    path("provisioning/jobs/<int:job_id>/bind/", installer_job_bind, name="installer-job-bind"),
    path("provisioning/jobs/<int:job_id>/submit/", installer_job_submit, name="installer-job-submit"),
    # Slot config & command controls
    path("slots/<int:slot_id>/commands/", slot_commands, name="slot-commands"),
    path("slots/<int:slot_id>/diagnostics/", slot_diagnostics, name="slot-diagnostics"),
    path("slots/<int:slot_id>/reboot/", slot_reboot, name="slot-reboot"),
    path("slots/<int:slot_id>/desired-config/", slot_desired_config, name="slot-desired-config"),
    path("slots/<int:slot_id>/suspend/", slot_suspend, name="slot-suspend"),
    path("slots/<int:slot_id>/resume/", slot_resume, name="slot-resume"),
]
