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

LUA_VERIFY_OTP = """
local otp_key = KEYS[1]
local cd_key = KEYS[2]
local actual_hash = ARGV[1]
local max_attempts = tonumber(ARGV[2])

local raw = redis.call('GET', otp_key)
if not raw then
  return {'ERR', 'invalid_or_expired_otp'}
end
local ok, rec = pcall(cjson.decode, raw)
if not ok or type(rec) ~= 'table' then
  redis.call('DEL', otp_key)
  return {'ERR', 'invalid_or_expired_otp'}
end
local attempts = tonumber(rec['attempts']) or 0
if attempts >= max_attempts then
  redis.call('DEL', otp_key)
  return {'ERR', 'otp_attempts_exceeded'}
end
if tostring(rec['hash'] or '') == actual_hash then
  redis.call('DEL', otp_key)
  redis.call('DEL', cd_key)
  return {'OK', ''}
end
attempts = attempts + 1
if attempts >= max_attempts then
  redis.call('DEL', otp_key)
  return {'ERR', 'otp_attempts_exceeded'}
end
local pttl = redis.call('PTTL', otp_key)
if pttl <= 0 then
  redis.call('DEL', otp_key)
  return {'ERR', 'invalid_or_expired_otp'}
end
rec['attempts'] = attempts
redis.call('PSETEX', otp_key, pttl, cjson.encode(rec))
return {'ERR', 'invalid_or_expired_otp'}
"""

_redis_client = None
_custom_dispatcher: Callable[[object, str, str], None] | None = None


def get_redis_client():
    global _redis_client
    if _redis_client is None:
        redis_url = os.environ.get("REDIS_URL", "redis://:dev_redis_password@localhost:6379")
        _redis_client = redis.Redis.from_url(
            redis_url,
            decode_responses=True,
            socket_connect_timeout=3,
            socket_timeout=5,
        )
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
    if not r.set(cd_key, "1", nx=True, ex=OTP_COOLDOWN_SEC):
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
    cd_key = _cooldown_key(user.id)
    max_attempts = _config_int("otp_max_attempts", DEFAULT_OTP_MAX_ATTEMPTS)
    actual = _hash_otp(user.id, candidate)

    try:
        res = r.eval(LUA_VERIFY_OTP, 2, key, cd_key, actual, str(max_attempts))
        status = str(res[0]) if res else "ERR"
        err_code = str(res[1]) if res and len(res) > 1 and res[1] else None
        if status == "OK":
            return True, None
        return False, err_code or "invalid_or_expired_otp"
    except (AttributeError, NotImplementedError):
        pass

    raw = r.get(key)
    if not raw:
        return False, "invalid_or_expired_otp"

    try:
        record = json.loads(raw)
    except (TypeError, ValueError):
        r.delete(key)
        return False, "invalid_or_expired_otp"

    attempts = int(record.get("attempts", 0))
    if attempts >= max_attempts:
        r.delete(key)
        return False, "otp_attempts_exceeded"

    expected = str(record.get("hash", ""))
    if hmac.compare_digest(expected, actual):
        r.delete(key)
        r.delete(cd_key)
        return True, None

    attempts += 1
    if attempts >= max_attempts:
        r.delete(key)
        return False, "otp_attempts_exceeded"

    record["attempts"] = attempts
    ttl = r.ttl(key)
    if not (isinstance(ttl, int) and ttl > 0):
        r.delete(key)
        return False, "invalid_or_expired_otp"
    r.set(key, json.dumps(record), ex=int(ttl))
    return False, "invalid_or_expired_otp"
