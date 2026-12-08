"""Authentication, OTP, Multi-Org Switching, Org Members/Scopes, Platform Orgs & Support Ops."""

from __future__ import annotations

from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView

from apps.accounts import mfa, otp
from apps.accounts.models import (
    ORG_ROLE_RANK,
    ORG_ROLES,
    AccountRoleScope,
    OrgMember,
    is_valid_phone_number,
    normalize_email,
    normalize_phone_number,
)
from apps.accounts.permissions import _claims
from apps.accounts.platform_gate import (
    PLATFORM_ORG_READ_ROLES,
    PLATFORM_ORG_WRITE_ROLES,
    staff_denied,
)
from apps.accounts.serializers import (
    LoginRequestSerializer,
    LoginResponseSerializer,
    LoginSerializer,
    MemberDeactivateResponseSerializer,
    MemberInviteRequestSerializer,
    MemberOutSerializer,
    MemberRoleUpdateRequestSerializer,
    MfaConfirmRequestSerializer,
    MfaConfirmResponseSerializer,
    MfaRequiredSerializer,
    MfaSetupRequestSerializer,
    MfaSetupResponseSerializer,
    OrgMembershipItemSerializer,
    OtpRequestResponseSerializer,
    OtpRequestSerializer,
    OtpVerifySerializer,
    PlatformOrgCreateSerializer,
    PlatformOrgOutSerializer,
    PlatformOrgUpdateSerializer,
    RefreshRequestSerializer,
    RefreshResponseSerializer,
    RoleScopesReplaceRequestSerializer,
    RoleScopesResponseSerializer,
    SupportForceResolveRequestSerializer,
    SupportForceResolveResponseSerializer,
    SupportSessionRequestSerializer,
    SupportSessionResponseSerializer,
    SupportSlotProvisioningRequestSerializer,
    SupportSlotProvisioningResponseSerializer,
    SupportTaskDispatchRequestSerializer,
    SupportTaskDispatchResponseSerializer,
    SwitchOrgRequestSerializer,
    build_token_pair_for_user,
    list_active_memberships,
    resolve_active_membership,
    resolve_user_by_identifier,
)
from apps.accounts.services import (
    refresh_is_revoked,
    register_session,
    session_id_is_revoked,
    touch_session,
)
from apps.accounts.session_tokens import SESSION_TTL_SEC, issue_scoped_session
from apps.auditing.models import AccountActivityLog, PlatformAuditLog
from apps.common.schemas import (
    CONFLICT_RESPONSE,
    RATE_LIMITED_RESPONSE,
    TAG_AUTH,
    TAG_ORG,
    TAG_PLATFORM,
    ErrorEnvelopeSerializer,
    error_responses,
)
from apps.devices.models import SensorGroup, SensorSlot
from apps.monitoring.ops_throttles import (
    LoginRateThrottle,
    OtpRequestThrottle,
    OtpVerifyThrottle,
)
from apps.tenants.context import admin_alias, tenant_context, user_context
from apps.tenants.models import Organization

User = get_user_model()


def _user_profile_envelope(user, member: OrgMember | None, roles: list[str]) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "phone_number": user.phone_number,
        "roles": roles,
        "org_id": str(member.org_id) if member else None,
        "org_name": member.org.name if member else None,
        "is_platform_staff": bool(user.is_platform_staff),
        "staff_role": user.staff_role,
        "mfa_enabled": mfa.is_confirmed(user) if user.is_platform_staff else False,
    }


def _issue_login_response(user, member: OrgMember | None, roles: list[str], tokens: dict, request):
    register_session(user, RefreshToken(tokens["refresh"]), request)
    return Response(
        {
            "access_token": tokens["access"],
            "refresh_token": tokens["refresh"],
            "user": _user_profile_envelope(user, member, roles),
        }
    )


class LoginView(APIView):
    """Dual password login (email / phone / username + password, TOTP MFA for platform staff)."""

    permission_classes = [AllowAny]
    throttle_classes = [LoginRateThrottle]

    @extend_schema(
        tags=[TAG_AUTH],
        operation_id="login",
        summary="Log in with identifier + password",
        auth=[],
        request=LoginRequestSerializer,
        responses={
            200: LoginResponseSerializer,
            401: ErrorEnvelopeSerializer,
            403: MfaRequiredSerializer,
            429: RATE_LIMITED_RESPONSE,
        },
    )
    def post(self, request, *args, **kwargs):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.user
        mfa_code = request.data.get("mfa_code")
        if user.is_platform_staff and not user.is_superuser:
            if not mfa.is_confirmed(user):
                return Response(
                    {
                        "error": "mfa_required",
                        "detail": "platform-staff accounts must enroll in TOTP MFA before logging in",
                        "enrolled": False,
                    },
                    status=403,
                )
            if not mfa.verify_login_code(user, mfa_code):
                return Response(
                    {
                        "error": "mfa_required",
                        "detail": "platform-staff accounts with TOTP enabled must verify a TOTP code",
                        "enrolled": True,
                    },
                    status=403,
                )
        return _issue_login_response(
            user, serializer.member, serializer.roles, serializer.validated_data, request
        )


@extend_schema(
    tags=[TAG_AUTH],
    operation_id="request_login_otp",
    summary="Request a 6-digit login OTP (SMS or email)",
    auth=[],
    request=OtpRequestSerializer,
    responses={
        200: OtpRequestResponseSerializer,
        **error_responses(400, 404),
        429: RATE_LIMITED_RESPONSE,
    },
)
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([OtpRequestThrottle])
def otp_request_view(request):
    serializer = OtpRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid input", "detail": serializer.errors}, status=400)

    identifier = serializer.validated_data["identifier"]
    user = resolve_user_by_identifier(identifier)
    if user is None or not user.is_active or user.is_platform_staff:
        # Platform staff require password + TOTP MFA and cannot use passwordless OTP.
        return Response({"error": "account not eligible for otp"}, status=404)

    channel = serializer.validated_data.get("channel")
    if not channel:
        channel = "email" if ("@" in identifier and user.email) else ("sms" if user.phone_number else "email")

    ok, val, err = otp.request_otp(user, channel)
    if not ok:
        if err == "otp_cooldown":
            return Response({"error": err, "retry_after_sec": val}, status=429)
        return Response({"error": err}, status=400)
    return Response({"sent": True, "channel": channel, "expires_in_sec": val})


@extend_schema(
    tags=[TAG_AUTH],
    operation_id="verify_login_otp",
    summary="Verify OTP and exchange for JWT token pair",
    auth=[],
    request=OtpVerifySerializer,
    responses={
        200: LoginResponseSerializer,
        **error_responses(400, 401),
        429: RATE_LIMITED_RESPONSE,
    },
)
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([OtpVerifyThrottle])
def otp_verify_view(request):
    serializer = OtpVerifySerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid input", "detail": serializer.errors}, status=400)

    identifier = serializer.validated_data["identifier"]
    user = resolve_user_by_identifier(identifier)
    if user is None or not user.is_active or user.is_platform_staff:
        return Response({"error": "invalid credentials"}, status=401)

    ok, err = otp.verify_otp(user, serializer.validated_data["code"])
    if not ok:
        return Response({"error": err or "invalid_or_expired_otp"}, status=401)

    member, roles = resolve_active_membership(user, org_id=serializer.validated_data.get("org_id"))
    refresh = build_token_pair_for_user(user, member, roles)
    return _issue_login_response(
        user,
        member,
        roles,
        {"access": str(refresh.access_token), "refresh": str(refresh)},
        request,
    )


class RefreshView(TokenRefreshView):
    """Refresh access token while re-deriving membership & roles from current DB state."""

    @extend_schema(
        tags=[TAG_AUTH],
        operation_id="refresh_token",
        summary="Refresh access token (C-14 DB re-derivation)",
        auth=[],
        request=RefreshRequestSerializer,
        responses={200: RefreshResponseSerializer, 401: ErrorEnvelopeSerializer},
    )
    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        if response.status_code != 200:
            return response
        try:
            old = RefreshToken(request.data.get("refresh"))
        except TokenError:
            return response

        user = User.objects.filter(id=old.payload.get("user_id")).first()
        if user is None or not user.is_active:
            return Response({"detail": "invalid user"}, status=401)
        if refresh_is_revoked(old):
            return Response({"detail": "session revoked"}, status=401)

        old["sid"] = old.payload.get("jti")
        touch_session(old)

        preferred_org_id = old.payload.get("org_id")
        try:
            member, roles = resolve_active_membership(user, org_id=preferred_org_id)
        except AuthenticationFailed:
            member, roles = None, []

        access = AccessToken.for_user(user)
        access["roles"] = roles
        if member is not None:
            access["org_id"] = str(member.org_id)
        if user.is_platform_staff:
            access["is_platform_staff"] = True
        if old.payload.get("jti"):
            access["sid"] = old.payload.get("jti")
        response.data["access"] = str(access)
        return response


@extend_schema(
    tags=[TAG_AUTH],
    operation_id="list_user_orgs",
    summary="List all active organizations belonging to the caller",
    responses={200: OrgMembershipItemSerializer(many=True), **error_responses(401)},
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def list_user_orgs(request):
    return Response(list_active_memberships(request.user))


@extend_schema(
    tags=[TAG_AUTH],
    operation_id="switch_org",
    summary="Switch active tenant context to another active organization membership",
    request=SwitchOrgRequestSerializer,
    responses={200: LoginResponseSerializer, **error_responses(400, 401, 403)},
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def switch_org(request):
    if request.user.is_platform_staff:
        return Response({"error": "platform staff must use /platform/support/session/"}, status=403)
    if session_id_is_revoked(_claims(request).get("sid")):
        return Response({"error": "session revoked"}, status=401)
    serializer = SwitchOrgRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid org_id", "detail": serializer.errors}, status=400)
    try:
        member, roles = resolve_active_membership(
            request.user, org_id=serializer.validated_data["org_id"]
        )
    except AuthenticationFailed as exc:
        return Response({"error": str(exc)}, status=403)

    refresh = build_token_pair_for_user(request.user, member, roles)
    return _issue_login_response(
        request.user,
        member,
        roles,
        {"access": str(refresh.access_token), "refresh": str(refresh)},
        request,
    )


# ---------------------------------------------------------------------------
# Staff TOTP MFA setup & confirm
# ---------------------------------------------------------------------------


@extend_schema(
    tags=[TAG_PLATFORM],
    operation_id="setup_staff_mfa",
    summary="(Re)issue staff TOTP enrollment",
    request=MfaSetupRequestSerializer,
    responses={200: MfaSetupResponseSerializer, **error_responses(401, 403)},
)
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([LoginRateThrottle])
def mfa_setup(request):
    claims = _claims(request)
    if claims.get("support_session") or claims.get("installer_session"):
        return Response({"error": "scoped session cannot manage MFA"}, status=403)
    user = request.user if request.user.is_authenticated else None
    if user is None:
        ident = str(request.data.get("username") or request.data.get("identifier") or "")
        password = str(request.data.get("password") or "")
        cand = resolve_user_by_identifier(ident)
        if cand is None or not cand.is_active or not cand.check_password(password):
            return Response({"error": "invalid credentials"}, status=401)
        if not cand.is_platform_staff or cand.is_superuser:
            return Response({"error": "caller lacks the support platform claim"}, status=403)
        if mfa.is_confirmed(cand):
            return Response(
                {"error": "enrollment already confirmed — log in with a TOTP code"},
                status=403,
            )
        user = cand
    if not user.is_platform_staff or user.is_superuser:
        return Response({"error": "caller lacks the support platform claim"}, status=403)
    was_confirmed = mfa.is_confirmed(user)
    if request.user.is_authenticated and was_confirmed:
        password = str(request.data.get("password") or "")
        code = str(request.data.get("code") or "")
        if not user.check_password(password) or not mfa.verify_login_code(user, code):
            return Response(
                {"error": "confirmed MFA requires current password and live TOTP code"},
                status=403,
            )
    row = mfa.provision(user)
    if was_confirmed:
        PlatformAuditLog.objects.create(
            actor=user,
            action="STAFF_MFA_RESET",
            target_type="user",
            target_id=str(user.id),
            ip_address=request.META.get("REMOTE_ADDR"),
            details={},
        )
    return Response(
        {
            "secret": row.secret,
            "otpauth_uri": mfa.provisioning_uri(user, row.secret),
            "confirmed": False,
        }
    )


@extend_schema(
    tags=[TAG_PLATFORM],
    operation_id="confirm_staff_mfa",
    summary="Confirm staff TOTP enrollment with first live code",
    request=MfaConfirmRequestSerializer,
    responses={200: MfaConfirmResponseSerializer, **error_responses(400, 401, 403)},
)
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([LoginRateThrottle])
def mfa_confirm(request):
    claims = _claims(request)
    if claims.get("support_session") or claims.get("installer_session"):
        return Response({"error": "scoped session cannot manage MFA"}, status=403)
    user = request.user if request.user.is_authenticated else None
    if user is None:
        ident = str(request.data.get("username") or request.data.get("identifier") or "")
        password = str(request.data.get("password") or "")
        cand = resolve_user_by_identifier(ident)
        if cand is None or not cand.is_active or not cand.check_password(password):
            return Response({"error": "invalid credentials"}, status=401)
        if not cand.is_platform_staff or cand.is_superuser:
            return Response({"error": "caller lacks the support platform claim"}, status=403)
        if mfa.is_confirmed(cand):
            return Response(
                {"error": "enrollment already confirmed — log in with a TOTP code"},
                status=403,
            )
        user = cand
    if not user.is_platform_staff or user.is_superuser:
        return Response({"error": "caller lacks the support platform claim"}, status=403)
    code = request.data.get("code")
    if not code:
        return Response({"error": "code required"}, status=400)
    if not mfa.confirm(user, code):
        return Response({"error": "invalid or already-confirmed code"}, status=400)
    return Response({"confirmed": True})


@extend_schema(
    tags=[TAG_PLATFORM],
    operation_id="disable_staff_mfa",
    summary="Disable optional staff TOTP MFA for the authenticated staff account",
    responses={
        200: inline_serializer(
            name="MfaDisableResponse",
            fields={"disabled": serializers.BooleanField(), "mfa_enabled": serializers.BooleanField()},
        ),
        **error_responses(401, 403),
    },
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def mfa_disable(request):
    claims = _claims(request)
    if claims.get("support_session") or claims.get("installer_session"):
        return Response({"error": "scoped session cannot manage MFA"}, status=403)
    user = request.user
    if not user.is_platform_staff or user.is_superuser:
        return Response({"error": "caller lacks the support platform claim"}, status=403)
    if mfa.is_confirmed(user):
        password = str(request.data.get("password") or "")
        code = str(request.data.get("code") or "")
        if not user.check_password(password) or not mfa.verify_login_code(user, code):
            return Response(
                {"error": "current password and live TOTP code required to disable MFA"},
                status=403,
            )
    mfa.disable(user)
    PlatformAuditLog.objects.create(
        actor=user,
        action="STAFF_MFA_DISABLED",
        target_type="user",
        target_id=str(user.id),
        ip_address=request.META.get("REMOTE_ADDR"),
        details={},
    )
    return Response({"disabled": True, "mfa_enabled": False})


# ---------------------------------------------------------------------------
# Tenant Org Member & AccountRoleScope management (owner-exclusive writes)
# ---------------------------------------------------------------------------


def _member_out(member: OrgMember) -> dict:
    return {
        "member_id": member.id,
        "user_id": member.user_id,
        "username": member.user.username,
        "email": member.user.email,
        "phone_number": member.user.phone_number,
        "role": member.role,
        "is_active": bool(member.is_active),
        "joined_at": member.joined_at.isoformat() if member.joined_at else None,
    }


def _require_owner(request):
    if "owner" not in set(_claims(request).get("roles", [])):
        return Response({"error": "caller is not the org owner"}, status=403)
    return None


@extend_schema(
    methods=["GET"],
    tags=[TAG_ORG],
    operation_id="list_org_members",
    summary="List organization members",
    responses={200: MemberOutSerializer(many=True), **error_responses(401, 403)},
)
@extend_schema(
    methods=["POST"],
    tags=[TAG_ORG],
    operation_id="invite_org_member",
    summary="Invite/add a user into the organization",
    request=MemberInviteRequestSerializer,
    responses={201: MemberOutSerializer, 409: CONFLICT_RESPONSE, **error_responses(400, 401, 403)},
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def org_members(request):
    org_id = _claims(request).get("org_id")
    if not org_id:
        return Response({"error": "no active org"}, status=403)

    if request.method == "GET":
        rows = OrgMember.objects.select_related("user").filter(org_id=org_id).order_by("id")
        return Response([_member_out(m) for m in rows])

    denied = _require_owner(request)
    if denied is not None:
        return denied

    serializer = MemberInviteRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid member payload", "detail": serializer.errors}, status=400)

    data = serializer.validated_data
    email_norm = normalize_email(data.get("email"))
    phone_raw = data.get("phone_number")
    phone_norm = normalize_phone_number(phone_raw)
    if phone_raw and not is_valid_phone_number(phone_norm):
        return Response({"error": "invalid phone_number format (expected +989... or E.164)"}, status=400)

    username = (data.get("username") or "").strip()
    if not username and not email_norm and not phone_norm:
        return Response({"error": "username, email, or phone_number is required"}, status=400)

    existing_user = None
    if email_norm:
        existing_user = User.objects.filter(email=email_norm).first()
    if existing_user is None and phone_norm:
        existing_user = User.objects.filter(phone_number=phone_norm).first()
    if existing_user is None and username:
        existing_user = User.objects.filter(username=username).first()

    with transaction.atomic():
        if existing_user is None:
            generated_username = username or email_norm or phone_norm
            password = (data.get("password") or "").strip()
            existing_user = User.objects.create(
                username=generated_username,
                email=email_norm,
                phone_number=phone_norm,
                first_name=(data.get("first_name") or "").strip(),
                last_name=(data.get("last_name") or "").strip(),
            )
            if password:
                existing_user.set_password(password)
            else:
                existing_user.set_unusable_password()
            existing_user.save()
        elif existing_user.is_platform_staff:
            return Response({"error": "platform staff cannot hold tenant memberships"}, status=409)

        if OrgMember.objects.filter(org_id=org_id, user=existing_user).exists():
            return Response({"error": "user is already a member of this organization"}, status=409)

        member = OrgMember.objects.create(
            org_id=org_id,
            user=existing_user,
            role=data["role"],
            is_active=True,
        )
        AccountActivityLog.objects.create(
            actor=request.user,
            org_id=org_id,
            action="ORG_MEMBER_ADDED",
            ip_address=request.META.get("REMOTE_ADDR"),
            details={"member_id": member.id, "target_user_id": existing_user.id, "role": member.role},
        )
    return Response(_member_out(member), status=201)


@extend_schema(
    tags=[TAG_ORG],
    operation_id="update_org_member_role",
    summary="Update a member's base role (owner-only)",
    parameters=[OpenApiParameter("member_id", int, OpenApiParameter.PATH)],
    request=MemberRoleUpdateRequestSerializer,
    responses={200: MemberOutSerializer, 409: CONFLICT_RESPONSE, **error_responses(400, 401, 403, 404)},
)
@api_view(["PATCH"])
@permission_classes([IsAuthenticated])
def update_member_role(request, member_id: int):
    denied = _require_owner(request)
    if denied is not None:
        return denied
    org_id = _claims(request).get("org_id")
    role = request.data.get("role")
    if role not in ORG_ROLES:
        return Response({"error": f"role must be one of {ORG_ROLES}"}, status=400)

    with transaction.atomic():
        Organization.objects.select_for_update().filter(org_id=org_id).first()
        member = (
            OrgMember.objects.select_for_update()
            .select_related("user")
            .filter(id=member_id, org_id=org_id)
            .first()
        )
        if member is None:
            return Response({"error": "member not found"}, status=404)
        if member.role == "owner" and role != "owner":
            active_owner_ids = list(
                OrgMember.objects.select_for_update()
                .filter(org_id=org_id, role="owner", is_active=True)
                .order_by("id")
                .values_list("pk", flat=True)
            )
            if not any(pk != member.pk for pk in active_owner_ids):
                return Response({"error": "cannot demote the last active org owner"}, status=409)
        old_role = member.role
        member.role = role
        member.save(update_fields=["role"])
        new_rank = ORG_ROLE_RANK.get(role, 1)
        if new_rank < ORG_ROLE_RANK.get(old_role, 1):
            higher_roles = [r for r, rk in ORG_ROLE_RANK.items() if rk > new_rank]
            if higher_roles:
                existing_target_scopes = set(
                    AccountRoleScope.objects.filter(
                        org_id=org_id, user=member.user, role=role
                    ).values_list("group_id", "slot_id")
                )
                higher_rows = list(
                    AccountRoleScope.objects.filter(
                        org_id=org_id, user=member.user, role__in=higher_roles
                    ).order_by("id")
                )
                to_delete_ids: list[int] = []
                to_update_ids: list[int] = []
                for row in higher_rows:
                    key = (row.group_id, row.slot_id)
                    if key in existing_target_scopes:
                        to_delete_ids.append(row.id)
                    else:
                        existing_target_scopes.add(key)
                        to_update_ids.append(row.id)
                if to_delete_ids:
                    AccountRoleScope.objects.filter(pk__in=to_delete_ids).delete()
                if to_update_ids:
                    AccountRoleScope.objects.filter(pk__in=to_update_ids).update(role=role)
        AccountActivityLog.objects.create(
            actor=request.user,
            org_id=org_id,
            action="ORG_MEMBER_ROLE_CHANGED",
            ip_address=request.META.get("REMOTE_ADDR"),
            details={"member_id": member.id, "old_role": old_role, "new_role": role},
        )
    return Response(_member_out(member))


@extend_schema(
    tags=[TAG_ORG],
    operation_id="deactivate_org_member",
    summary="Soft-deactivate an organization member (owner-only)",
    parameters=[OpenApiParameter("member_id", int, OpenApiParameter.PATH)],
    responses={200: MemberDeactivateResponseSerializer, 409: CONFLICT_RESPONSE, **error_responses(401, 403, 404)},
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def deactivate_member(request, member_id: int):
    denied = _require_owner(request)
    if denied is not None:
        return denied
    org_id = _claims(request).get("org_id")
    with transaction.atomic():
        Organization.objects.select_for_update().filter(org_id=org_id).first()
        member = OrgMember.objects.select_for_update().filter(id=member_id, org_id=org_id).first()
        if member is None:
            return Response({"error": "member not found"}, status=404)
        if member.role == "owner" and member.is_active:
            active_owner_ids = list(
                OrgMember.objects.select_for_update()
                .filter(org_id=org_id, role="owner", is_active=True)
                .order_by("id")
                .values_list("pk", flat=True)
            )
            if not any(pk != member.pk for pk in active_owner_ids):
                return Response({"error": "cannot deactivate the last active org owner"}, status=409)
        member.is_active = False
        member.save(update_fields=["is_active"])
        AccountActivityLog.objects.create(
            actor=request.user,
            org_id=org_id,
            action="ORG_MEMBER_DEACTIVATED",
            ip_address=request.META.get("REMOTE_ADDR"),
            details={"member_id": member.id, "target_user_id": member.user_id},
        )
    return Response({"member_id": member.id, "is_active": False})


@extend_schema(
    methods=["GET"],
    tags=[TAG_ORG],
    operation_id="list_member_scopes",
    summary="Inspect a member's SensorGroup/SensorSlot scopes",
    parameters=[OpenApiParameter("member_id", int, OpenApiParameter.PATH)],
    responses={200: RoleScopesResponseSerializer, **error_responses(401, 403, 404)},
)
@extend_schema(
    methods=["PUT"],
    tags=[TAG_ORG],
    operation_id="replace_member_scopes",
    summary="Replace a member's SensorGroup/SensorSlot access scopes (owner-only)",
    parameters=[OpenApiParameter("member_id", int, OpenApiParameter.PATH)],
    request=RoleScopesReplaceRequestSerializer,
    responses={200: RoleScopesResponseSerializer, **error_responses(400, 401, 403, 404)},
)
@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def member_scopes(request, member_id: int):
    org_id = _claims(request).get("org_id")
    if not org_id:
        return Response({"error": "no active org"}, status=403)
    member = OrgMember.objects.filter(id=member_id, org_id=org_id).first()
    if member is None:
        return Response({"error": "member not found"}, status=404)

    if request.method == "GET":
        if "owner" not in set(_claims(request).get("roles", [])) and member.user_id != request.user.id:
            return Response({"error": "forbidden"}, status=403)
        rows = AccountRoleScope.objects.filter(org_id=org_id, user=member.user).order_by("id")
        return Response(
            {
                "member_id": member.id,
                "user_id": member.user_id,
                "scopes": [
                    {
                        "id": r.id,
                        "role": r.role,
                        "group_id": r.group_id,
                        "slot_id": r.slot_id,
                        "assigned_at": r.assigned_at.isoformat() if r.assigned_at else None,
                    }
                    for r in rows
                ],
            }
        )

    denied = _require_owner(request)
    if denied is not None:
        return denied

    serializer = RoleScopesReplaceRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid scopes", "detail": serializer.errors}, status=400)

    entries = serializer.validated_data["scopes"]
    validated: list[tuple[str, int | None, int | None]] = []
    seen: set[tuple[str, int | None, int | None]] = set()
    for item in entries:
        role = item.get("role") or member.role
        if ORG_ROLE_RANK.get(role, 1) > ORG_ROLE_RANK.get(member.role, 1):
            return Response({"error": "scope role cannot exceed member base role"}, status=400)
        group_id = item.get("group_id")
        slot_id = item.get("slot_id")
        if group_id is not None and not SensorGroup.objects.filter(org_id=org_id, pk=group_id).exists():
            return Response({"error": f"group {group_id} not found in org"}, status=400)
        if slot_id is not None and not SensorSlot.objects.filter(org_id=org_id, pk=slot_id).exists():
            return Response({"error": f"slot {slot_id} not found in org"}, status=400)
        key = (role, group_id, slot_id)
        if key in seen:
            return Response({"error": "duplicate scope entry"}, status=400)
        seen.add(key)
        validated.append(key)

    with transaction.atomic():
        AccountRoleScope.objects.filter(org_id=org_id, user=member.user).delete()
        created_rows = []
        for role, group_id, slot_id in validated:
            try:
                with transaction.atomic():
                    row = AccountRoleScope.objects.create(
                        org_id=org_id,
                        user=member.user,
                        role=role,
                        group_id=group_id,
                        slot_id=slot_id,
                    )
            except IntegrityError:
                transaction.set_rollback(True)
                return Response({"error": "duplicate scope entry"}, status=400)
            created_rows.append(row)
        AccountActivityLog.objects.create(
            actor=request.user,
            org_id=org_id,
            action="MEMBER_SCOPES_UPDATED",
            ip_address=request.META.get("REMOTE_ADDR"),
            details={"member_id": member.id, "scope_count": len(created_rows)},
        )

    return Response(
        {
            "member_id": member.id,
            "user_id": member.user_id,
            "scopes": [
                {
                    "id": r.id,
                    "role": r.role,
                    "group_id": r.group_id,
                    "slot_id": r.slot_id,
                    "assigned_at": r.assigned_at.isoformat() if r.assigned_at else None,
                }
                for r in created_rows
            ],
        }
    )


# ---------------------------------------------------------------------------
# Controlled B2B Platform Organization management
# ---------------------------------------------------------------------------


def _org_out(org: Organization) -> dict:
    return {
        "org_id": str(org.org_id),
        "name": org.name,
        "contact_email": org.contact_email,
        "contact_phone": org.contact_phone,
        "is_active": True if org.is_active is None else bool(org.is_active),
        "created_at": org.created_at.isoformat() if org.created_at else None,
    }


@extend_schema(
    methods=["GET"],
    tags=[TAG_PLATFORM],
    operation_id="platform_list_orgs",
    summary="List B2B tenant organizations (platform admin/support)",
    responses={200: PlatformOrgOutSerializer(many=True), **error_responses(401, 403)},
)
@extend_schema(
    methods=["POST"],
    tags=[TAG_PLATFORM],
    operation_id="platform_create_org",
    summary="Create a new B2B organization and optional initial owner",
    request=PlatformOrgCreateSerializer,
    responses={201: PlatformOrgOutSerializer, 409: CONFLICT_RESPONSE, **error_responses(400, 401, 403)},
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def platform_orgs(request):
    if request.method == "GET":
        denied = staff_denied(request, PLATFORM_ORG_READ_ROLES)
        if denied is not None:
            return denied
        # Organizations are RLS-gated, so platform discovery queries via admin_alias().
        orgs = Organization.objects.using(admin_alias()).order_by("created_at")
        return Response([_org_out(o) for o in orgs])

    denied = staff_denied(request, PLATFORM_ORG_WRITE_ROLES)
    if denied is not None:
        return denied

    serializer = PlatformOrgCreateSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid organization payload", "detail": serializer.errors}, status=400)
    data = serializer.validated_data

    org_uuid = uuid4()
    owner_username = (data.get("owner_username") or "").strip()
    owner_email = normalize_email(data.get("owner_email"))
    owner_phone = normalize_phone_number(data.get("owner_phone_number"))

    owner = None
    if owner_username or owner_email or owner_phone:
        owner = (
            (User.objects.filter(email=owner_email).first() if owner_email else None)
            or (User.objects.filter(phone_number=owner_phone).first() if owner_phone else None)
            or (User.objects.filter(username=owner_username).first() if owner_username else None)
        )
        if owner is not None and owner.is_platform_staff:
            PlatformAuditLog.objects.create(
                actor=request.user,
                action="PLATFORM_ORG_CREATE_REJECTED",
                target_type="organization",
                target_id=None,
                ip_address=request.META.get("REMOTE_ADDR"),
                details={
                    "name": data["name"].strip(),
                    "reason": "حساب کارکنان پلتفرم نمی‌تواند مالک سازمان مشتری باشد",
                },
            )
            return Response({"error": "platform staff cannot be org owner"}, status=409)

    with transaction.atomic():
        with tenant_context(org_uuid):
            org = Organization.objects.create(
                org_id=org_uuid,
                name=data["name"].strip(),
                contact_email=normalize_email(data.get("contact_email")),
                contact_phone=normalize_phone_number(data.get("contact_phone")),
                is_active=True,
            )
            if owner_username or owner_email or owner_phone:
                if owner is None:
                    owner = User.objects.create(
                        username=owner_username or owner_email or owner_phone,
                        email=owner_email,
                        phone_number=owner_phone,
                    )
                    if data.get("owner_password"):
                        owner.set_password(data["owner_password"])
                    else:
                        owner.set_unusable_password()
                    owner.save()

                OrgMember.objects.create(org=org, user=owner, role="owner", is_active=True)

            PlatformAuditLog.objects.create(
                actor=request.user,
                action="PLATFORM_ORG_CREATED",
                target_type="organization",
                target_id=str(org.org_id),
                ip_address=request.META.get("REMOTE_ADDR"),
                details={"name": org.name},
            )
    return Response(_org_out(org), status=201)


@extend_schema(
    methods=["GET"],
    tags=[TAG_PLATFORM],
    operation_id="platform_get_org",
    summary="Retrieve one organization",
    parameters=[OpenApiParameter("org_id", str, OpenApiParameter.PATH)],
    responses={200: PlatformOrgOutSerializer, **error_responses(401, 403, 404)},
)
@extend_schema(
    methods=["PATCH"],
    tags=[TAG_PLATFORM],
    operation_id="platform_update_org",
    summary="Update organization metadata or active state",
    parameters=[OpenApiParameter("org_id", str, OpenApiParameter.PATH)],
    request=PlatformOrgUpdateSerializer,
    responses={200: PlatformOrgOutSerializer, **error_responses(400, 401, 403, 404)},
)
@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticated])
def platform_org_detail(request, org_id: UUID):
    if request.method == "GET":
        denied = staff_denied(request, PLATFORM_ORG_READ_ROLES)
        if denied is not None:
            return denied
        org = Organization.objects.using(admin_alias()).filter(org_id=org_id).first()
        if org is None:
            return Response({"error": "organization not found"}, status=404)
        return Response(_org_out(org))

    denied = staff_denied(request, PLATFORM_ORG_WRITE_ROLES)
    if denied is not None:
        return denied

    serializer = PlatformOrgUpdateSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({"error": "invalid update", "detail": serializer.errors}, status=400)

    with transaction.atomic(), tenant_context(org_id):
        org = Organization.objects.filter(org_id=org_id).first()
        if org is None:
            return Response({"error": "organization not found"}, status=404)
        data = serializer.validated_data
        update_fields = []
        if "name" in data:
            org.name = data["name"].strip()
            update_fields.append("name")
        if "contact_email" in data:
            org.contact_email = normalize_email(data["contact_email"])
            update_fields.append("contact_email")
        if "contact_phone" in data:
            org.contact_phone = normalize_phone_number(data["contact_phone"])
            update_fields.append("contact_phone")
        if "is_active" in data:
            org.is_active = data["is_active"]
            update_fields.append("is_active")
        if update_fields:
            org.save(update_fields=update_fields)
        PlatformAuditLog.objects.create(
            actor=request.user,
            action="PLATFORM_ORG_UPDATED",
            target_type="organization",
            target_id=str(org.org_id),
            ip_address=request.META.get("REMOTE_ADDR"),
            details={"fields": update_fields},
        )
    return Response(_org_out(org))


# ---------------------------------------------------------------------------
# Audited platform support session & whitelisted support ops
# ---------------------------------------------------------------------------


@extend_schema(
    tags=[TAG_PLATFORM],
    operation_id="list_support_sessions",
    summary="List recent audited support sessions for the staff console",
    responses={
        200: serializers.ListField(child=serializers.DictField()),
        **error_responses(401, 403),
    },
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def support_sessions_list(request):
    denied = staff_denied(request, PLATFORM_ORG_READ_ROLES)
    if denied is not None:
        return denied

    now = timezone.now()
    tehran_tz = ZoneInfo("Asia/Tehran")
    rows = (
        AccountActivityLog.objects.using(admin_alias())
        .filter(action="SUPPORT_ORG_ENTER")
        .select_related("actor", "org")
        .order_by("-timestamp")[:50]
    )
    items = []
    for row in rows:
        details = row.details if isinstance(row.details, dict) else {}
        ts = row.timestamp or now
        elapsed_sec = max(0, int((now - ts).total_seconds()))
        remaining_sec = max(0, int(SESSION_TTL_SEC - elapsed_sec))
        items.append(
            {
                "id": str(row.id),
                "org_id": str(row.org_id),
                "org_name": row.org.name if row.org else "",
                "staff_name": row.actor.username if row.actor else "کارشناس",
                "staff_role": (row.actor.staff_role if row.actor else None) or "support",
                "incident_id": str(details.get("incident_id") or "—"),
                "reason": str(details.get("reason") or ""),
                "mode": "read_only",
                "started_clock": ts.astimezone(tehran_tz).strftime("%H:%M"),
                "remaining_sec": remaining_sec,
                "is_active": remaining_sec > 0,
            }
        )
    return Response(items)


@extend_schema(
    tags=[TAG_PLATFORM],
    operation_id="open_support_session",
    summary="Open an audited 15-minute org-scoped support session (staff-not-superuser)",
    request=SupportSessionRequestSerializer,
    responses={200: SupportSessionResponseSerializer, **error_responses(400, 401, 403)},
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def support_session(request):
    user = request.user
    if (
        not user.is_platform_staff
        or user.is_superuser
        or getattr(user, "staff_role", None) not in PLATFORM_ORG_READ_ROLES
    ):
        return Response({"error": "caller lacks the support platform claim"}, status=403)

    incident = str(request.data.get("incident_id") or "").strip()
    if not incident:
        return Response({"error": "incident_id required"}, status=400)

    raw_org_id = str(request.data.get("org_id") or "").strip()
    try:
        org_uuid = str(UUID(raw_org_id))
    except (ValueError, AttributeError):
        return Response({"error": "unknown org_id"}, status=400)

    with transaction.atomic(), tenant_context(org_uuid):
        org = Organization.objects.filter(org_id=org_uuid).first()
        if org is None:
            return Response({"error": "unknown org_id"}, status=400)

        token = issue_scoped_session(
            user,
            org_id=org.org_id,
            kind="support",
            extra_claims={"incident_id": incident},
        )
        AccountActivityLog.objects.create(
            actor=user,
            org=org,
            action="SUPPORT_ORG_ENTER",
            ip_address=request.META.get("REMOTE_ADDR"),
            details={"incident_id": incident, "reason": request.data.get("reason", "")},
        )
        PlatformAuditLog.objects.create(
            actor=user,
            action="SUPPORT_SESSION_OPENED",
            target_type="support_session",
            target_id=str(org.org_id),
            ip_address=request.META.get("REMOTE_ADDR"),
            details={
                "org_name": org.name,
                "incident_id": incident,
                "reason": request.data.get("reason", ""),
            },
        )
        return Response(
            {
                "access_token": str(token),
                "org_id": str(org.org_id),
                "incident_id": incident,
                "expires_in_sec": SESSION_TTL_SEC,
            }
        )


def _support_op_context(request):
    user = request.user
    if (
        not user.is_platform_staff
        or user.is_superuser
        or getattr(user, "staff_role", None) not in PLATFORM_ORG_READ_ROLES
    ):
        return None, None, Response({"error": "no active support session for this org"}, status=403)
    claims = _claims(request)
    if not claims.get("support_session") or not claims.get("org_id"):
        return None, None, Response({"error": "no active support session for this org"}, status=403)
    return claims.get("org_id"), claims.get("incident_id"), None


def _audit_support_op(request, org_id, action, incident_id, details, *, slot_id=None):
    AccountActivityLog.objects.create(
        actor=request.user,
        org_id=org_id,
        slot_id=slot_id,
        action=action,
        ip_address=request.META.get("REMOTE_ADDR"),
        details={"incident_id": incident_id, **details},
    )


@extend_schema(
    tags=[TAG_PLATFORM],
    operation_id="support_slot_provisioning",
    summary="Suspend or resume a SensorSlot inside an audited support session",
    parameters=[OpenApiParameter("slot_id", int, OpenApiParameter.PATH)],
    request=SupportSlotProvisioningRequestSerializer,
    responses={
        200: SupportSlotProvisioningResponseSerializer,
        409: CONFLICT_RESPONSE,
        **error_responses(400, 401, 403, 404),
    },
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def support_slot_provisioning(request, slot_id: int):
    org_id, incident_id, denied = _support_op_context(request)
    if denied is not None:
        return denied
    action = request.data.get("action")
    if action not in {"suspend", "resume"}:
        return Response({"error": "action must be suspend or resume"}, status=400)

    slot = SensorSlot.objects.filter(pk=slot_id, org_id=org_id).first()
    if slot is None:
        return Response({"error": "slot not found in the session org"}, status=404)

    from apps.provisioning.services import ProvisioningConflictError, resume_slot, suspend_slot

    reason = str(request.data.get("reason") or "")
    try:
        if action == "suspend":
            updated = suspend_slot(slot, actor=request.user, reason=reason)
        else:
            updated = resume_slot(slot, actor=request.user, reason=reason)
    except ProvisioningConflictError as exc:
        return Response({"error": str(exc)}, status=409)

    _audit_support_op(
        request,
        org_id,
        "SUPPORT_OP_SLOT_PROVISIONING",
        incident_id,
        {"slot_id": slot.id, "action": action, "status": updated.provisioning_status, "reason": reason},
        slot_id=slot.id,
    )
    return Response({"slot_id": updated.id, "provisioning_status": updated.provisioning_status})


@extend_schema(
    tags=[TAG_PLATFORM],
    operation_id="support_alert_force_resolve",
    summary="Force-resolve an alert inside an audited support session",
    parameters=[OpenApiParameter("alert_id", str, OpenApiParameter.PATH)],
    request=SupportForceResolveRequestSerializer,
    responses={
        200: SupportForceResolveResponseSerializer,
        **error_responses(400, 401, 403, 404),
    },
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def support_alert_force_resolve(request, alert_id: UUID):
    org_id, incident_id, denied = _support_op_context(request)
    if denied is not None:
        return denied
    reason = str(request.data.get("reason") or "").strip()
    if not reason:
        return Response({"error": "reason required"}, status=400)

    from apps.alerts.models import AlertInstance

    alert = AlertInstance.objects.filter(alert_id=alert_id, org_id=org_id).first()
    if alert is None:
        return Response({"error": "alert not found in the session org"}, status=404)

    alert.status = "RESOLVED"
    alert.resolved_at = timezone.now()
    alert.resolved_reason = reason
    alert.save(update_fields=["status", "resolved_at", "resolved_reason"])

    _audit_support_op(
        request,
        org_id,
        "SUPPORT_OP_ALERT_FORCE_RESOLVE",
        incident_id,
        {"alert_id": str(alert.alert_id), "reason": reason},
        slot_id=alert.slot_id,
    )
    return Response({"alert_id": str(alert.alert_id), "resolved": True})


@extend_schema(
    tags=[TAG_PLATFORM],
    operation_id="support_task_dispatch",
    summary="Dispatch a whitelisted support maintenance task",
    request=SupportTaskDispatchRequestSerializer,
    responses={202: SupportTaskDispatchResponseSerializer, **error_responses(400, 401, 403, 404)},
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def support_task_dispatch(request):
    org_id, incident_id, denied = _support_op_context(request)
    if denied is not None:
        return denied

    task = request.data.get("task")
    reason = str(request.data.get("reason") or "").strip()
    if task not in {"rebuild_threshold_cache", "rebuild_slot_cache", "trigger_los_watchdog"}:
        return Response({"error": "unknown task"}, status=400)
    if not reason:
        return Response({"error": "reason required"}, status=400)

    if task == "rebuild_slot_cache":
        slot_id = request.data.get("slot_id")
        if slot_id is None:
            return Response({"error": "slot_id required"}, status=400)
        slot = SensorSlot.objects.filter(pk=slot_id, org_id=org_id).first()
        if slot is None:
            return Response({"error": "slot not found in the session org"}, status=404)
        from apps.devices.cache import invalidate_slot_caches

        invalidate_slot_caches(slot_id=slot.id, org_id=org_id, unit_id=slot.active_unit_id)
        dispatched = f"invalidated caches for slot {slot.id}"
    elif task == "rebuild_threshold_cache":
        from apps.alerts.tasks import cache_daily_thresholds

        cache_daily_thresholds.delay()
        dispatched = "threshold recache dispatched"
    else:
        from apps.alerts.tasks import los_watchdog_sweep

        los_watchdog_sweep.delay()
        dispatched = "los watchdog sweep dispatched"

    _audit_support_op(
        request,
        org_id,
        "SUPPORT_OP_TASK_DISPATCH",
        incident_id,
        {"task": task, "result": dispatched, "reason": reason},
    )
    return Response({"task": task, "dispatched": dispatched}, status=202)
