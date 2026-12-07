"""Telemetry URLs (mounted at api/v1/)."""

from django.urls import path

from apps.telemetry.views import (
    list_metrics,
    slot_telemetry_aggregates,
    slot_telemetry_export,
    slot_telemetry_history,
    slot_telemetry_latest,
    slots_telemetry_summary,
    telemetry_report_summary,
)

app_name = "telemetry"

urlpatterns = [
    path("telemetry/metrics/", list_metrics, name="metric-list"),
    path("telemetry/report-summary/", telemetry_report_summary, name="telemetry-report-summary"),
    path("slots/telemetry/summary/", slots_telemetry_summary, name="slots-telemetry-summary"),
    path("slots/<int:slot_id>/telemetry/", slot_telemetry_history, name="slot-telemetry-history"),
    path("slots/<int:slot_id>/telemetry/latest/", slot_telemetry_latest, name="slot-telemetry-latest"),
    path(
        "slots/<int:slot_id>/telemetry/aggregates/",
        slot_telemetry_aggregates,
        name="slot-telemetry-aggregates",
    ),
    path("slots/<int:slot_id>/telemetry/export/", slot_telemetry_export, name="slot-telemetry-export"),
]
