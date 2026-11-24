"""Alerts, Thresholds, Profiles, Maintenance Mutes & Subscriptions URLs."""

from django.urls import path

from apps.alerts.views import (
    alert_acknowledge,
    alert_resolve,
    alert_subscription_delete,
    alert_subscriptions,
    apply_slot_profile,
    export_alerts,
    list_alerts,
    maintenance_mute_delete,
    maintenance_mutes,
    threshold_detail,
    threshold_profiles,
    thresholds_collection,
)

app_name = "alerts"

urlpatterns = [
    path("alerts/", list_alerts, name="alerts-list"),
    path("alerts/export/", export_alerts, name="alerts-export"),
    path("alerts/<uuid:alert_id>/acknowledge/", alert_acknowledge, name="alert-acknowledge"),
    path("alerts/<uuid:alert_id>/resolve/", alert_resolve, name="alert-resolve"),
    path("thresholds/", thresholds_collection, name="thresholds-collection"),
    path("thresholds/<int:rule_id>/", threshold_detail, name="threshold-detail"),
    path("threshold-profiles/", threshold_profiles, name="threshold-profiles"),
    path("slots/<int:slot_id>/threshold-profile/", apply_slot_profile, name="slot-threshold-profile"),
    path("mutes/", maintenance_mutes, name="maintenance-mutes"),
    path("mutes/<int:mute_id>/", maintenance_mute_delete, name="maintenance-mute-delete"),
    path("alert-subscriptions/", alert_subscriptions, name="alert-subscriptions"),
    path(
        "alert-subscriptions/<int:sub_id>/",
        alert_subscription_delete,
        name="alert-subscription-delete",
    ),
]
