"""DRF rate throttles for Parsense authentication & strict ops endpoints."""

from rest_framework.throttling import SimpleRateThrottle


class UserRateThrottle3PerMinute(SimpleRateThrottle):
    """Strict 3/min throttle per authenticated user (password change)."""

    scope = "auth_strict"

    def get_cache_key(self, request, view):
        user = getattr(request, "user", None)
        ident = user.get_username() if (user and user.is_authenticated) else self.get_ident(request)
        return self.cache_format % {"scope": self.scope, "ident": ident}


def _extract_login_identifier(request) -> str:
    from apps.accounts.models import is_valid_phone_number, normalize_phone_number

    try:
        data = getattr(request, "data", None)
        getter = getattr(data, "get", None)
        if callable(getter):
            for key in ("identifier", "username", "email", "phone_number"):
                val = str(getter(key) or "").strip().lower()
                if val:
                    if "@" not in val:
                        norm_phone = normalize_phone_number(val)
                        if is_valid_phone_number(norm_phone) or (key == "phone_number" and norm_phone):
                            return norm_phone
                    return val
    except Exception:
        pass
    return ""


class LoginRateThrottle(SimpleRateThrottle):
    """60/min per attempted login identifier to limit brute-force without blocking bursts."""

    scope = "auth_login"

    def get_cache_key(self, request, view):
        identifier = _extract_login_identifier(request)
        ident = f"login:{identifier}" if identifier else self.get_ident(request)
        return self.cache_format % {"scope": self.scope, "ident": ident}


class OtpRequestThrottle(SimpleRateThrottle):
    """5/min per requested OTP target identifier."""

    scope = "otp_request"

    def get_cache_key(self, request, view):
        identifier = _extract_login_identifier(request)
        ident = f"otp_req:{identifier}" if identifier else self.get_ident(request)
        return self.cache_format % {"scope": self.scope, "ident": ident}


class OtpVerifyThrottle(SimpleRateThrottle):
    """10/min per OTP verification target identifier."""

    scope = "otp_verify"

    def get_cache_key(self, request, view):
        identifier = _extract_login_identifier(request)
        ident = f"otp_ver:{identifier}" if identifier else self.get_ident(request)
        return self.cache_format % {"scope": self.scope, "ident": ident}


class ClientErrorRateThrottle(SimpleRateThrottle):
    """20/min throttle per authenticated user or client IP for frontend error reports."""

    scope = "client_errors"

    def get_cache_key(self, request, view):
        claims = getattr(request, "jwt_claims", None)
        user_id = claims.get("user_id") if isinstance(claims, dict) else None
        if user_id:
            ident = f"user:{user_id}"
        else:
            ident = self.get_ident(request)
        return self.cache_format % {"scope": self.scope, "ident": ident}
