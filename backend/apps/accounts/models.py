"""Parsense Accounts — identity, dual auth, multi-org membership & RBAC scopes."""

from __future__ import annotations

import re

from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models
from django.db.models import F, Q, Value
from django.db.models.functions import Coalesce, Now

ORG_ROLES = ("owner", "operator", "viewer")
ORG_ROLE_RANK = {"viewer": 1, "operator": 2, "owner": 3}
STAFF_ROLES = ("admin", "support", "hardware", "installer")

_PHONE_CLEAN_RE = re.compile(r"[\s\-\(\)]+")
_PERSIAN_ARABIC_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_E164_RE = re.compile(r"^\+[1-9]\d{7,14}$", re.ASCII)


def normalize_email(raw: str | None) -> str | None:
    """Normalize email address; blank strings map to SQL NULL."""
    if raw is None:
        return None
    val = str(raw).strip().lower()
    return val or None


def normalize_phone_number(raw: str | None) -> str | None:
    """Normalize phone number into E.164 (converting Iranian 09xxxxxxxxx -> +989xxxxxxxxx)."""
    if raw is None:
        return None
    cleaned = _PHONE_CLEAN_RE.sub("", str(raw).strip().translate(_PERSIAN_ARABIC_DIGITS))
    if not cleaned:
        return None
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
    elif cleaned.startswith("09") and len(cleaned) == 11 and cleaned[1:].isdigit():
        cleaned = "+98" + cleaned[1:]
    elif cleaned.startswith("9") and len(cleaned) == 10 and cleaned.isdigit():
        cleaned = "+98" + cleaned
    elif cleaned.startswith("98") and not cleaned.startswith("+") and cleaned.isdigit():
        cleaned = "+" + cleaned
    return cleaned


def is_valid_phone_number(normalized: str | None) -> bool:
    return bool(normalized and _E164_RE.match(normalized))


class ParsenseUserManager(UserManager):
    """User manager preserving NULL for empty email/phone_number on unique constraints."""

    use_in_migrations = True

    def _create_user(self, username, email, password, **extra_fields):
        email_norm = normalize_email(email)
        extra_fields["phone_number"] = normalize_phone_number(extra_fields.get("phone_number"))
        if not username:
            raise ValueError("The given username must be set")
        user = self.model(username=username, email=email_norm, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(username, email, password, **extra_fields)

    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        return self._create_user(username, email, password, **extra_fields)


class User(AbstractUser):
    """Custom user supporting username/email/phone dual auth and platform staff roles."""

    id = models.AutoField(primary_key=True)
    email = models.EmailField(max_length=254, unique=True, null=True, blank=True)
    phone_number = models.CharField(max_length=20, unique=True, null=True, blank=True)
    is_platform_staff = models.BooleanField(default=False)
    staff_role = models.CharField(max_length=30, null=True, blank=True)

    objects = ParsenseUserManager()

    class Meta:
        db_table = "accounts_user"
        constraints = [
            models.CheckConstraint(
                check=Q(staff_role__isnull=True) | Q(staff_role__in=list(STAFF_ROLES)),
                name="ck_accounts_user_staff_role",
            ),
        ]

    def clean(self):
        super().clean()
        self.email = normalize_email(self.email)
        self.phone_number = normalize_phone_number(self.phone_number)
        if isinstance(self.staff_role, str):
            self.staff_role = self.staff_role.strip().lower() or None

    def save(self, *args, **kwargs):
        update_fields = kwargs.get("update_fields")
        if update_fields is None or "email" in update_fields:
            self.email = normalize_email(self.email)
        if update_fields is None or "phone_number" in update_fields:
            self.phone_number = normalize_phone_number(self.phone_number)
        if update_fields is None or "staff_role" in update_fields:
            if isinstance(self.staff_role, str):
                self.staff_role = self.staff_role.strip().lower() or None
        super().save(*args, **kwargs)


class PlatformStaffMFA(models.Model):
    """TOTP MFA enrollment for platform staff (two-step confirm before login succeeds)."""

    user = models.OneToOneField(
        "accounts.User", on_delete=models.CASCADE, related_name="platform_mfa"
    )
    secret = models.CharField(max_length=64)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = "platform_staff_mfa"


class OrgMember(models.Model):
    """Tenant membership binding a User to an Organization with a single base role."""

    id = models.AutoField(primary_key=True)
    org = models.ForeignKey("tenants.Organization", on_delete=models.RESTRICT, related_name="+")
    user = models.ForeignKey(
        User, db_column="user", on_delete=models.RESTRICT, related_name="+"
    )
    role = models.CharField(max_length=50)
    is_active = models.BooleanField(default=True, null=True)
    joined_at = models.DateTimeField(null=True, db_default=Now())

    class Meta:
        db_table = "org_members"
        constraints = [
            models.UniqueConstraint(fields=["org", "user"], name="uq_org_members_org_user"),
            models.CheckConstraint(
                check=Q(role__in=list(ORG_ROLES)),
                name="ck_org_members_role",
            ),
        ]
        indexes = [
            models.Index(fields=["user"], name="idx_org_members_user"),
        ]


class AccountRoleScope(models.Model):
    """Optional narrowing of operator/viewer access to specific SensorGroup or SensorSlot rows."""

    id = models.AutoField(primary_key=True)
    org = models.ForeignKey("tenants.Organization", on_delete=models.RESTRICT, related_name="+")
    user = models.ForeignKey(
        User, db_column="user", on_delete=models.RESTRICT, related_name="+"
    )
    role = models.CharField(max_length=50)
    group = models.ForeignKey(
        "devices.SensorGroup",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="+",
    )
    slot = models.ForeignKey(
        "devices.SensorSlot",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="+",
    )
    assigned_at = models.DateTimeField(null=True, db_default=Now())

    class Meta:
        db_table = "account_role_scopes"
        constraints = [
            models.CheckConstraint(
                check=Q(role__in=list(ORG_ROLES)),
                name="ck_account_role_scopes_role",
            ),
            models.UniqueConstraint(
                Coalesce(F("group"), Value(-1)),
                Coalesce(F("slot"), Value(-1)),
                F("org"),
                F("user"),
                F("role"),
                name="uq_account_role_scopes_scope",
            ),
        ]
        indexes = [
            models.Index(fields=["org", "user"], name="idx_role_scopes_org_user"),
        ]


class UserSession(models.Model):
    """Per-login refresh token register enabling selective session listing & revocation."""

    id = models.AutoField(primary_key=True)
    user = models.ForeignKey("accounts.User", on_delete=models.RESTRICT, related_name="+")
    refresh_jti = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(null=True, db_default=Now())
    last_seen_at = models.DateTimeField(null=True, db_default=Now())
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=400, null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "user_sessions"
        indexes = [
            models.Index(fields=["user", "revoked_at"], name="idx_user_sessions_user"),
        ]
