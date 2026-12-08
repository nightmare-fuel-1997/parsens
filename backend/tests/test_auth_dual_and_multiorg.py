"""Tests for dual login (email/phone OTP + password), multi-org switch & staff MFA/support."""

from __future__ import annotations

import pyotp
import pytest

from apps.accounts import mfa, otp
from apps.accounts.models import OrgMember, User
from tests.conftest import auth_headers_for


@pytest.mark.django_db
def test_dual_password_login_via_email_and_normalized_phone(api_client, org_factory, user_factory):
    org = org_factory("Mazandaran Gas")
    user_factory(
        org=org,
        role="owner",
        username="ali_rezaei",
        email="Ali@Example.com",
        phone_number="09123456789",
        password="ValidPass!123",
    )

    # Email login (case-insensitive)
    r1 = api_client.post(
        "/api/v1/auth/login/",
        {"identifier": "ali@example.com", "password": "ValidPass!123"},
        format="json",
    )
    assert r1.status_code == 200
    assert r1.json()["user"]["phone_number"] == "+989123456789"
    assert r1.json()["user"]["org_id"] == str(org.org_id)

    # Iranian local mobile format 09... normalized cleanly
    r2 = api_client.post(
        "/api/v1/auth/login/",
        {"identifier": "09123456789", "password": "ValidPass!123"},
        format="json",
    )
    assert r2.status_code == 200
    assert r2.json()["access_token"]


@pytest.mark.django_db
def test_sms_otp_request_verify_and_cooldown(api_client, org_factory, user_factory):
    org = org_factory("OTP Org")
    user_factory(
        org=org,
        role="operator",
        username="op_sms",
        phone_number="09111112233",
    )

    captured = []
    otp.set_otp_dispatcher(lambda u, code, ch: captured.append((u.id, code, ch)))

    req = api_client.post(
        "/api/v1/auth/otp/request/",
        {"identifier": "+989111112233", "channel": "sms"},
        format="json",
    )
    assert req.status_code == 200
    assert req.json()["channel"] == "sms"
    assert len(captured) == 1
    code = captured[0][1]

    # Cooldown prevents SMS spam immediately
    req_spam = api_client.post(
        "/api/v1/auth/otp/request/",
        {"identifier": "09111112233", "channel": "sms"},
        format="json",
    )
    assert req_spam.status_code == 429

    # Wrong OTP fails 401; correct OTP yields valid token pair
    bad = api_client.post(
        "/api/v1/auth/otp/verify/",
        {"identifier": "+989111112233", "code": "000000"},
        format="json",
    )
    assert bad.status_code == 401

    good = api_client.post(
        "/api/v1/auth/otp/verify/",
        {"identifier": "09111112233", "code": code},
        format="json",
    )
    assert good.status_code == 200
    assert good.json()["user"]["roles"] == ["operator"]


@pytest.mark.django_db
def test_multi_org_listing_switching_and_refresh_c14_fail_closed(api_client, org_factory, user_factory):
    org_1 = org_factory("Org First")
    org_2 = org_factory("Org Second")
    supervisor = user_factory(org=org_1, role="owner", email="sup@parsense.ir")
    OrgMember.objects.create(org=org_2, user=supervisor, role="viewer", is_active=True)

    login = api_client.post(
        "/api/v1/auth/login/",
        {"identifier": "sup@parsense.ir", "password": "Str0ngPass!23"},
        format="json",
    )
    assert login.status_code == 200
    access_1 = login.json()["access_token"]
    refresh_1 = login.json()["refresh_token"]

    orgs_res = api_client.get(
        "/api/v1/auth/orgs/",
        HTTP_AUTHORIZATION=f"Bearer {access_1}",
    )
    assert orgs_res.status_code == 200
    assert len(orgs_res.json()) == 2

    sw = api_client.post(
        "/api/v1/auth/switch-org/",
        {"org_id": str(org_2.org_id)},
        HTTP_AUTHORIZATION=f"Bearer {access_1}",
        format="json",
    )
    assert sw.status_code == 200
    assert sw.json()["user"]["org_id"] == str(org_2.org_id)
    assert sw.json()["user"]["roles"] == ["viewer"]
    refresh_2 = sw.json()["refresh_token"]

    # C-14: deactivate membership -> refresh yields org-less access token
    OrgMember.objects.filter(org=org_2, user=supervisor).update(is_active=False)
    ref = api_client.post(
        "/api/v1/auth/token/refresh/",
        {"refresh": refresh_2},
        format="json",
    )
    assert ref.status_code == 200
    # Token still refreshes for org_1 fallback only if explicitly requested or becomes org-less
    from rest_framework_simplejwt.tokens import AccessToken

    decoded = AccessToken(ref.json()["access"])
    assert "org_id" not in decoded.payload
    _ = refresh_1


@pytest.mark.django_db
def test_platform_staff_mfa_support_session_and_platform_org_crud(api_client, user_factory):
    staff = user_factory(
        username="support_op",
        password="StaffPass!23",
        is_platform_staff=True,
        staff_role="admin",
    )

    # Without TOTP enabled -> password login succeeds directly (2FA is optional)
    direct_login = api_client.post(
        "/api/v1/auth/login/",
        {"identifier": "support_op", "password": "StaffPass!23"},
        format="json",
    )
    assert direct_login.status_code == 200
    assert direct_login.json()["user"]["mfa_enabled"] is False

    # Optional enrollment: setup + confirm enables TOTP for future logins
    setup = api_client.post(
        "/api/v1/auth/mfa/setup/",
        {"username": "support_op", "password": "StaffPass!23"},
        format="json",
    )
    assert setup.status_code == 200
    secret = setup.json()["secret"]
    totp_code = pyotp.TOTP(secret).now()

    conf = api_client.post(
        "/api/v1/auth/mfa/confirm/",
        {"username": "support_op", "password": "StaffPass!23", "code": totp_code},
        format="json",
    )
    assert conf.status_code == 200
    assert conf.json()["confirmed"] is True

    # Once TOTP is enabled, password-only login asks for TOTP code
    blocked = api_client.post(
        "/api/v1/auth/login/",
        {"identifier": "support_op", "password": "StaffPass!23"},
        format="json",
    )
    assert blocked.status_code == 403
    assert blocked.json()["error"] == "mfa_required"
    assert blocked.json()["enrolled"] is True

    # Staff login succeeds with live TOTP code
    ok_login = api_client.post(
        "/api/v1/auth/login/",
        {"identifier": "support_op", "password": "StaffPass!23", "mfa_code": pyotp.TOTP(secret).now()},
        format="json",
    )
    assert ok_login.status_code == 200
    assert ok_login.json()["user"]["mfa_enabled"] is True
    staff_headers = {"HTTP_AUTHORIZATION": f"Bearer {ok_login.json()['access_token']}"}

    # Create controlled B2B organization + initial owner
    create_org = api_client.post(
        "/api/v1/platform/orgs/",
        {
            "name": "Controlled B2B Gas Co",
            "owner_username": "b2b_owner",
            "owner_phone_number": "09120001122",
        },
        **staff_headers,
        format="json",
    )
    assert create_org.status_code == 201
    new_org_id = create_org.json()["org_id"]
    assert User.objects.filter(username="b2b_owner", phone_number="+989120001122").exists()

    # Open audited 15m support session
    sess = api_client.post(
        "/api/v1/platform/support/session/",
        {"org_id": new_org_id, "incident_id": "INC-101"},
        **staff_headers,
        format="json",
    )
    assert sess.status_code == 200
    assert sess.json()["expires_in_sec"] == 900
    _ = mfa
