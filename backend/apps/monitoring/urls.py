"""Monitoring public & scrape URLs (mounted at api/v1/)."""

from django.urls import path

from apps.monitoring.views import (
    client_error_report,
    hardware_time,
    health,
    metrics,
    status_page,
)

app_name = "monitoring"

urlpatterns = [
    path("health/", health, name="health"),
    path("hardware/time/", hardware_time, name="hardware-time"),
    path("status/", status_page, name="status-page"),
    path("metrics/", metrics, name="metrics"),
    path("client-errors/", client_error_report, name="client-error-report"),
]
