"""Ops & self-service session URLs (mounted at api/v1/)."""

from django.urls import path

from apps.monitoring import ops_views

app_name = "ops"

urlpatterns = [
    path("audit-logs/", ops_views.audit_logs, name="audit-logs"),
    path("platform/audit-logs/", ops_views.platform_audit_logs, name="platform-audit-logs"),
    path("reconciliation/", ops_views.reconciliation, name="reconciliation"),
    path("auth/password/change/", ops_views.password_change, name="password-change"),
    path("auth/sessions/", ops_views.sessions, name="sessions"),
    path("auth/sessions/<int:session_id>/", ops_views.session_revoke, name="session-revoke"),
]
