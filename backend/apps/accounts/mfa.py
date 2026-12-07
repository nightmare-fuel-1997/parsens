"""MFA for platform-staff accounts — Security Architecture §4.5 (optional TOTP).

Policy:
- TOTP MFA is OPTIONAL for platform-staff accounts: if a staff account has a
  confirmed enrollment in `PlatformStaffMFA`, login enforces TOTP verification;
  otherwise password login succeeds directly and staff can optionally enable/disable
  TOTP inside the Staff Console.
- Enrollment is a two-step dance: POST mfa/setup returns the secret + otpauth
  URI; POST mfa/confirm verifies the first live code and flips confirmed_at.
"""

from django.utils import timezone
import pyotp

from apps.accounts.models import PlatformStaffMFA

WINDOW = 1  # ±30s clock skew tolerance (RFC 6238 recommendation)
ISSUER = "Parsense"


def _totp(secret: str) -> pyotp.TOTP:
    return pyotp.TOTP(secret)


def provision(user) -> PlatformStaffMFA:
    """(Re)issue an UNCONFIRMED enrollment for the staff user. Called on
    mfa/setup; idempotent in effect — each call replaces the pending secret
    (an abandoned enrollment can never half-exist)."""
    secret = pyotp.random_base32()
    row, _ = PlatformStaffMFA.objects.update_or_create(
        user=user,
        defaults={"secret": secret, "confirmed_at": None},
    )
    return row


def provisioning_uri(user, secret: str) -> str:
    return _totp(secret).provisioning_uri(name=user.username, issuer_name=ISSUER)


def confirm(user, code) -> bool:
    """Verify the first live code and mark the enrollment CONFIRMED. A wrong
    code leaves the row unconfirmed (retry allowed) — and login stays blocked."""
    row = PlatformStaffMFA.objects.filter(user=user).first()
    if row is None or row.confirmed_at is not None:
        return False
    if not _totp(row.secret).verify(str(code).strip(), valid_window=WINDOW):
        return False
    row.confirmed_at = timezone.now()
    row.save(update_fields=["confirmed_at"])
    return True


def is_confirmed(user) -> bool:
    return PlatformStaffMFA.objects.filter(
        user=user, confirmed_at__isnull=False
    ).exists()


def verify_login_code(user, code) -> bool:
    """The login-time check. Missing row or missing code ⇒ False (the caller
    turns that into 403 mfa_required with an enrollment pointer)."""
    if code is None or not str(code).strip():
        return False
    row = PlatformStaffMFA.objects.filter(user=user).first()
    if row is None or row.confirmed_at is None:
        return False
    return _totp(row.secret).verify(str(code).strip(), valid_window=WINDOW)


def disable(user) -> bool:
    """Remove any TOTP enrollment for the user (opt-out of optional MFA)."""
    deleted, _ = PlatformStaffMFA.objects.filter(user=user).delete()
    return deleted > 0
