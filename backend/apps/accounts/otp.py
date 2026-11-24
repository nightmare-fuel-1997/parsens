"""Redis-backed 6-digit OTP authentication service (SMS & email channels).

Stores only HMAC-SHA256 digests of OTP codes in Redis under keys:
  parsense:otp:login:{user_id}
with attempt counter and resend cooldown. Delivery goes through a pluggable
dispatcher hook (`dispatch_otp_code`) so SMS/email providers can be wired cleanly
without altering auth logic or exposing raw OTPs in HTTP responses.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
from typing import Callable

import redis
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger(__name__)

DEFAULT_OTP_TTL_SEC = 180
DEFAULT_OTP_MAX_ATTEMPTS = 5
OTP_COOLDOWN_SEC = 60

_redis_client = None
_custom_dispatcher: Callable[[object, str, str], None] | None = None


def get_redis_client():
    global _redis_client
    if _redis_client is None:
        redis_url = os.environ.get("REDIS_URL", "redis://:dev_redis_password@localhost:6379")
        _redis_client = redis.Redis.from_url(redis_url, decode_responses=True)
    return _redis_client


def set_redis_client(client) -> None:
    """Inject a mock/fake Redis client in tests."""
    global _redis_client
    _redis_client = client


def set_otp_dispatcher(dispatcher: Callable[[object, str, str], None] | None) -> None:
    """Register a pluggable SMS/email OTP delivery callback (or reset to None)."""
    global _custom_dispatcher
    _custom_dispatcher = dispatcher


def _config_int(key: str, default: int) -> int:
    try:
        from apps.system_config.models import SystemConfiguration

        raw = SystemConfiguration.objects.filter(key=key).values_list("value", flat=True).first()
        if raw is not None:
            val = int(str(raw).strip())
            if val > 0:
                return val
    except Exception:
        pass
    return default


def _hash_otp(user_id: int, code: str) -> str:
    secret = str(getattr(settings, "SECRET_KEY", "parsense-dev-key")).encode("utf-8")
    msg = f"{user_id}:{code}".encode("utf-8")
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()


def _otp_key(user_id: int) -> str:
    return f"parsense:otp:login:{user_id}"


def _cooldown_key(user_id: int) -> str:
    return f"parsense:otp:cooldown:{user_id}"


def dispatch_otp_code(user, code: str, channel: str) -> None:
    """Send an OTP via configured SMS/email adapter or enqueue on `notifications`."""
    if _custom_dispatcher is not None:
        _custom_dispatcher(user, code, channel)
        return
    try:
        from apps.alerts.tasks import dispatch_notification

        target = user.phone_number if channel == "sms" else user.email
        dispatch_notification.delay(
            {
                "kind": "otp_login",
                "channel": channel,
                "user_id": user.id,
                "recipient": target,
                "code": code,
            }
        )
    except Exception:
        # Never crash dev/test login flow if worker queue is disabled; never log raw OTP.
        logger.info("OTP generated for user_id=%s channel=%s", user.id, channel)


def request_otp(user, channel: str, *, client=None) -> tuple[bool, int, str | None]:
    """Generate and dispatch a 6-digit login OTP for `user`.

    Returns ``(sent, ttl_or_retry_after, error_code)``.
    """
    if channel == "sms" and not user.phone_number:
        return False, 0, "phone_number_not_configured"
    if channel == "email" and not user.email:
        return False, 0, "email_not_configured"
    if channel not in {"sms", "email"}:
        return False, 0, "unsupported_channel"

    r = client or get_redis_client()
    cd_key = _cooldown_key(user.id)
    if r.get(cd_key):
        ttl = r.ttl(cd_key)
        return False, max(1, int(ttl) if isinstance(ttl, int) and ttl > 0 else OTP_COOLDOWN_SEC), "otp_cooldown"

    ttl_sec = _config_int("otp_ttl_sec", DEFAULT_OTP_TTL_SEC)
    code = f"{secrets.randbelow(1_000_000):06d}"
    record = {
        "hash": _hash_otp(user.id, code),
        "attempts": 0,
        "channel": channel,
        "issued_at": int(timezone.now().timestamp()),
    }
    r.set(_otp_key(user.id), json.dumps(record), ex=ttl_sec)
    r.set(cd_key, "1", ex=OTP_COOLDOWN_SEC)
    dispatch_otp_code(user, code, channel)
    return True, ttl_sec, None


def verify_otp(user, code: str, *, client=None) -> tuple[bool, str | None]:
    """Verify and consume a login OTP in constant time.

    Returns ``(ok, error_code)`` where error_code is None on success.
    """
    candidate = str(code or "").strip()
    if not candidate:
        return False, "invalid_or_expired_otp"

    r = client or get_redis_client()
    key = _otp_key(user.id)
    raw = r.get(key)
    if not raw:
        return False, "invalid_or_expired_otp"

    try:
        record = json.loads(raw)
    except (TypeError, ValueError):
        r.delete(key)
        return False, "invalid_or_expired_otp"

    max_attempts = _config_int("otp_max_attempts", DEFAULT_OTP_MAX_ATTEMPTS)
    attempts = int(record.get("attempts", 0))
    if attempts >= max_attempts:
        r.delete(key)
        return False, "otp_attempts_exceeded"

    expected = str(record.get("hash", ""))
    actual = _hash_otp(user.id, candidate)
    if hmac.compare_digest(expected, actual):
        r.delete(key)
        r.delete(_cooldown_key(user.id))
        return True, None

    attempts += 1
    if attempts >= max_attempts:
        r.delete(key)
        return False, "otp_attempts_exceeded"

    record["attempts"] = attempts
    ttl = r.ttl(key)
    rem_ttl = int(ttl) if isinstance(ttl, int) and ttl > 0 else DEFAULT_OTP_TTL_SEC
    r.set(key, json.dumps(record), ex=rem_ttl)
    return False, "invalid_or_expired_otp"
