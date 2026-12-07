"""Accounts, Authentication, Multi-Org, Member Scopes & Platform Org URLs (mounted at api/v1/)."""

from django.urls import path

from apps.accounts.views import (
    LoginView,
    RefreshView,
    deactivate_member,
    list_user_orgs,
    member_scopes,
    mfa_confirm,
    mfa_disable,
    mfa_setup,
    org_members,
    otp_request_view,
    otp_verify_view,
    platform_org_detail,
    platform_orgs,
    support_alert_force_resolve,
    support_session,
    support_sessions_list,
    support_slot_provisioning,
    support_task_dispatch,
    switch_org,
    update_member_role,
)

app_name = "accounts"

urlpatterns = [
    # Authentication (dual password / OTP, refresh, multi-org)
    path("auth/login/", LoginView.as_view(), name="auth-login"),
    path("auth/otp/request/", otp_request_view, name="auth-otp-request"),
    path("auth/otp/verify/", otp_verify_view, name="auth-otp-verify"),
    path("auth/token/refresh/", RefreshView.as_view(), name="auth-refresh"),
    path("auth/orgs/", list_user_orgs, name="auth-orgs"),
    path("auth/switch-org/", switch_org, name="auth-switch-org"),
    # Staff MFA enrollment (optional)
    path("auth/mfa/setup/", mfa_setup, name="mfa-setup"),
    path("auth/mfa/confirm/", mfa_confirm, name="mfa-confirm"),
    path("auth/mfa/disable/", mfa_disable, name="mfa-disable"),
    # Organization member & scope management (owner-exclusive writes)
    path("org/members/", org_members, name="org-members"),
    path("org/members/<int:member_id>/", update_member_role, name="org-member-role"),
    path(
        "org/members/<int:member_id>/deactivate/",
        deactivate_member,
        name="org-member-deactivate",
    ),
    path("org/members/<int:member_id>/scopes/", member_scopes, name="org-member-scopes"),
    # Controlled B2B Platform Org Management
    path("platform/orgs/", platform_orgs, name="platform-orgs"),
    path("platform/orgs/<uuid:org_id>/", platform_org_detail, name="platform-org-detail"),
    # Audited Platform Support Session & Ops
    path("platform/support/sessions/", support_sessions_list, name="support-sessions-list"),
    path("platform/support/session/", support_session, name="support-session"),
    path(
        "platform/support/slots/<int:slot_id>/provisioning/",
        support_slot_provisioning,
        name="support-slot-provisioning",
    ),
    path(
        "platform/support/alerts/<uuid:alert_id>/force-resolve/",
        support_alert_force_resolve,
        name="support-alert-force-resolve",
    ),
    path("platform/support/tasks/dispatch/", support_task_dispatch, name="support-task-dispatch"),
]
