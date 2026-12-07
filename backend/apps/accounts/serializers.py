"""Authentication, Multi-Org, Member Scope, Platform Org & Support serializers."""

from __future__ import annotations

from uuid import UUID

from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import (
    ORG_ROLE_RANK,
    ORG_ROLES,
    AccountRoleScope,
    OrgMember,
    is_valid_phone_number,
    normalize_email,
    normalize_phone_number,
)
from apps.tenants.context import tenant_context, user_context

User = get_user_model()


def resolve_user_by_identifier(identifier: str):
    """Resolve active/matching User from email, E.164/Iranian phone, or username."""
    raw = str(identifier or "").strip()
    if not raw:
        return None

    if "@" in raw:
        email_norm = normalize_email(raw)
        user = User.objects.filter(email=email_norm).first()
        if user is not None:
            return user

    phone_norm = normalize_phone_number(raw)
    if phone_norm and is_valid_phone_number(phone_norm):
        user = User.objects.filter(phone_number=phone_norm).first()
        if user is not None:
            return user

    return User.objects.filter(username=raw).first()


def resolve_active_membership(user, org_id=None):
    """Return `(member, sorted_roles)` or `(None, [])` for platform staff.

    Raises `AuthenticationFailed` when a non-staff user has zero active org
    memberships (or is not active in the requested `org_id`, or org is inactive).
    """
    if user.is_platform_staff:
        return None, []

    with transaction.atomic(), user_context(user.id):
        qs = OrgMember.objects.filter(user=user, is_active=True)
        if org_id is not None:
            try:
                target_uuid = str(UUID(str(org_id)))
            except (ValueError, TypeError):
                raise AuthenticationFailed("invalid org_id")
            member = qs.filter(org_id=target_uuid).first()
            if member is None:
                raise AuthenticationFailed("no active membership for target org")
            with tenant_context(member.org_id):
                org_obj = member.org
                if org_obj.is_active is False:
                    raise AuthenticationFailed("organization is inactive")
                extra_roles = set(
                    AccountRoleScope.objects.filter(user=user, org=org_obj).values_list(
                        "role", flat=True
                    )
                )
        else:
            candidates = list(qs.order_by("joined_at", "id"))
            if not candidates:
                raise AuthenticationFailed("no active org membership")
            member = None
            extra_roles = set()
            for cand in candidates:
                with tenant_context(cand.org_id):
                    cand_org = cand.org
                    if cand_org.is_active is False:
                        continue
                    member = cand
                    extra_roles = set(
                        AccountRoleScope.objects.filter(user=user, org=cand_org).values_list(
                            "role", flat=True
                        )
                    )
                    break
            if member is None:
                raise AuthenticationFailed("organization is inactive")
    max_rank = ORG_ROLE_RANK.get(member.role, 1)
    clamped_extra = {r for r in extra_roles if ORG_ROLE_RANK.get(r, 0) <= max_rank}
    return member, sorted({member.role} | clamped_extra)


def list_active_memberships(user) -> list[dict]:
    """Return all active org memberships with roles for multi-org switching."""
    if user.is_platform_staff:
        return []
    result: list[dict] = []
    with transaction.atomic(), user_context(user.id):
        members = list(
            OrgMember.objects.filter(user=user, is_active=True).order_by("joined_at", "id")
        )
        for member in members:
            with tenant_context(member.org_id):
                org_obj = member.org
                if org_obj.is_active is False:
                    continue
                extra_roles = set(
                    AccountRoleScope.objects.filter(user=user, org=org_obj).values_list(
                        "role", flat=True
                    )
                )
                max_rank = ORG_ROLE_RANK.get(member.role, 1)
                clamped_extra = {r for r in extra_roles if ORG_ROLE_RANK.get(r, 0) <= max_rank}
                result.append(
                    {
                        "org_id": str(org_obj.org_id),
                        "org_name": org_obj.name,
                        "base_role": member.role,
                        "roles": sorted({member.role} | clamped_extra),
                        "joined_at": member.joined_at.isoformat() if member.joined_at else None,
                    }
                )
    return result


def build_token_pair_for_user(user, member, roles: list[str]) -> RefreshToken:
    """Mint a RefreshToken (and paired AccessToken) with Parsense JWT claims."""
    refresh = RefreshToken.for_user(user)
    refresh["roles"] = roles
    if member is not None:
        refresh["org_id"] = str(member.org_id)
    if user.is_platform_staff:
        refresh["is_platform_staff"] = True
    refresh["sid"] = refresh.payload.get("jti")
    return refresh


class LoginSerializer(serializers.Serializer):
    """Dual password login supporting identifier/username/email/phone_number + optional org_id."""

    identifier = serializers.CharField(required=False, allow_blank=True)
    username = serializers.CharField(required=False, allow_blank=True)
    email = serializers.CharField(required=False, allow_blank=True)
    phone_number = serializers.CharField(required=False, allow_blank=True)
    password = serializers.CharField(write_only=True)
    org_id = serializers.UUIDField(required=False, allow_null=True)
    mfa_code = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        raw_ident = (
            attrs.get("identifier")
            or attrs.get("email")
            or attrs.get("phone_number")
            or attrs.get("username")
            or ""
        ).strip()
        password = attrs.get("password") or ""
        if not raw_ident or not password:
            raise AuthenticationFailed("identifier and password are required")

        user = resolve_user_by_identifier(raw_ident)
        if user is None or not user.is_active or not user.check_password(password):
            raise AuthenticationFailed("invalid credentials")

        org_id = attrs.get("org_id")
        member, roles = resolve_active_membership(user, org_id=org_id)
        refresh = build_token_pair_for_user(user, member, roles)
        self.user = user
        self.member = member
        self.roles = roles
        return {
            "access": str(refresh.access_token),
            "refresh": str(refresh),
        }


# ---------------------------------------------------------------------------
# Request / Response Serializers (also used for OpenAPI schema validation)
# ---------------------------------------------------------------------------


class UserProfileSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    username = serializers.CharField()
    email = serializers.EmailField(allow_null=True)
    phone_number = serializers.CharField(allow_null=True)
    roles = serializers.ListField(child=serializers.ChoiceField(choices=list(ORG_ROLES)))
    org_id = serializers.UUIDField(allow_null=True)
    org_name = serializers.CharField(allow_null=True)
    is_platform_staff = serializers.BooleanField()
    staff_role = serializers.CharField(allow_null=True)


class LoginRequestSerializer(serializers.Serializer):
    identifier = serializers.CharField(
        required=False,
        help_text="Email, phone number (+989.../09...), or username.",
    )
    username = serializers.CharField(required=False)
    password = serializers.CharField()
    org_id = serializers.UUIDField(required=False, allow_null=True)
    mfa_code = serializers.CharField(required=False)


class LoginResponseSerializer(serializers.Serializer):
    access_token = serializers.CharField()
    refresh_token = serializers.CharField()
    user = UserProfileSerializer()


class MfaRequiredSerializer(serializers.Serializer):
    error = serializers.CharField()
    detail = serializers.CharField()
    enrolled = serializers.BooleanField()


class OtpRequestSerializer(serializers.Serializer):
    identifier = serializers.CharField(help_text="Email, phone number, or username.")
    channel = serializers.ChoiceField(choices=["sms", "email"], required=False)


class OtpRequestResponseSerializer(serializers.Serializer):
    sent = serializers.BooleanField()
    channel = serializers.ChoiceField(choices=["sms", "email"])
    expires_in_sec = serializers.IntegerField()


class OtpVerifySerializer(serializers.Serializer):
    identifier = serializers.CharField()
    code = serializers.CharField(max_length=10)
    org_id = serializers.UUIDField(required=False, allow_null=True)


class RefreshRequestSerializer(serializers.Serializer):
    refresh = serializers.CharField()


class RefreshResponseSerializer(serializers.Serializer):
    access = serializers.CharField()


class OrgMembershipItemSerializer(serializers.Serializer):
    org_id = serializers.UUIDField()
    org_name = serializers.CharField()
    base_role = serializers.ChoiceField(choices=list(ORG_ROLES))
    roles = serializers.ListField(child=serializers.ChoiceField(choices=list(ORG_ROLES)))
    joined_at = serializers.DateTimeField(allow_null=True)


class SwitchOrgRequestSerializer(serializers.Serializer):
    org_id = serializers.UUIDField()


class MfaSetupRequestSerializer(serializers.Serializer):
    username = serializers.CharField(required=False)
    password = serializers.CharField(required=False)


class MfaSetupResponseSerializer(serializers.Serializer):
    secret = serializers.CharField()
    otpauth_uri = serializers.CharField()
    confirmed = serializers.BooleanField()


class MfaConfirmRequestSerializer(serializers.Serializer):
    code = serializers.CharField()
    username = serializers.CharField(required=False)
    password = serializers.CharField(required=False)


class MfaConfirmResponseSerializer(serializers.Serializer):
    confirmed = serializers.BooleanField()


class MemberInviteRequestSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150, required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_null=True, allow_blank=True)
    phone_number = serializers.CharField(max_length=20, required=False, allow_null=True, allow_blank=True)
    password = serializers.CharField(required=False, allow_blank=True)
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    role = serializers.ChoiceField(choices=list(ORG_ROLES))


class MemberOutSerializer(serializers.Serializer):
    member_id = serializers.IntegerField()
    user_id = serializers.IntegerField()
    username = serializers.CharField()
    email = serializers.EmailField(allow_null=True)
    phone_number = serializers.CharField(allow_null=True)
    role = serializers.ChoiceField(choices=list(ORG_ROLES))
    is_active = serializers.BooleanField()
    joined_at = serializers.DateTimeField(allow_null=True)


class MemberRoleUpdateRequestSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=list(ORG_ROLES))


class MemberDeactivateResponseSerializer(serializers.Serializer):
    member_id = serializers.IntegerField()
    is_active = serializers.BooleanField()


class RoleScopeEntrySerializer(serializers.Serializer):
    group_id = serializers.IntegerField(required=False, allow_null=True)
    slot_id = serializers.IntegerField(required=False, allow_null=True)
    role = serializers.ChoiceField(choices=list(ORG_ROLES), required=False)


class RoleScopesReplaceRequestSerializer(serializers.Serializer):
    scopes = RoleScopeEntrySerializer(many=True)


class RoleScopeOutSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    role = serializers.ChoiceField(choices=list(ORG_ROLES))
    group_id = serializers.IntegerField(allow_null=True)
    slot_id = serializers.IntegerField(allow_null=True)
    assigned_at = serializers.DateTimeField(allow_null=True)


class RoleScopesResponseSerializer(serializers.Serializer):
    member_id = serializers.IntegerField()
    user_id = serializers.IntegerField()
    scopes = RoleScopeOutSerializer(many=True)


class PlatformOrgCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    contact_email = serializers.EmailField(required=False, allow_null=True, allow_blank=True)
    contact_phone = serializers.CharField(max_length=20, required=False, allow_null=True, allow_blank=True)
    owner_username = serializers.CharField(max_length=150, required=False, allow_blank=True)
    owner_email = serializers.EmailField(required=False, allow_null=True, allow_blank=True)
    owner_phone_number = serializers.CharField(max_length=20, required=False, allow_null=True, allow_blank=True)
    owner_password = serializers.CharField(required=False, allow_blank=True)


class PlatformOrgUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200, required=False)
    contact_email = serializers.EmailField(required=False, allow_null=True, allow_blank=True)
    contact_phone = serializers.CharField(max_length=20, required=False, allow_null=True, allow_blank=True)
    is_active = serializers.BooleanField(required=False)


class PlatformOrgOutSerializer(serializers.Serializer):
    org_id = serializers.UUIDField()
    name = serializers.CharField()
    contact_email = serializers.EmailField(allow_null=True)
    contact_phone = serializers.CharField(allow_null=True)
    is_active = serializers.BooleanField()
    created_at = serializers.DateTimeField(allow_null=True)


class SupportSessionRequestSerializer(serializers.Serializer):
    org_id = serializers.UUIDField()
    incident_id = serializers.CharField()
    reason = serializers.CharField(required=False, allow_blank=True)


class SupportSessionResponseSerializer(serializers.Serializer):
    access_token = serializers.CharField()
    org_id = serializers.UUIDField()
    incident_id = serializers.CharField()
    expires_in_sec = serializers.IntegerField()


class SupportSlotProvisioningRequestSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=["suspend", "resume"])
    reason = serializers.CharField(required=False, allow_blank=True)


class SupportSlotProvisioningResponseSerializer(serializers.Serializer):
    slot_id = serializers.IntegerField()
    provisioning_status = serializers.CharField()


class SupportForceResolveRequestSerializer(serializers.Serializer):
    reason = serializers.CharField()


class SupportForceResolveResponseSerializer(serializers.Serializer):
    alert_id = serializers.UUIDField()
    resolved = serializers.BooleanField()


class SupportTaskDispatchRequestSerializer(serializers.Serializer):
    task = serializers.ChoiceField(
        choices=["rebuild_threshold_cache", "rebuild_slot_cache", "trigger_los_watchdog"]
    )
    slot_id = serializers.IntegerField(required=False, allow_null=True)
    reason = serializers.CharField()


class SupportTaskDispatchResponseSerializer(serializers.Serializer):
    task = serializers.CharField()
    dispatched = serializers.CharField()
