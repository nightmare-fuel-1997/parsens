"""WebSocket JWT authentication & connection limiter helpers."""

from __future__ import annotations

import os
from urllib.parse import parse_qs

import redis
from django.contrib.auth import get_user_model
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import AccessToken

User = get_user_model()
_redis_client = None


def get_ws_redis():
    global _redis_client
    if _redis_client is None:
        url = os.environ.get("REDIS_URL", "redis://:dev_redis_password@localhost:6379")
        _redis_client = redis.Redis.from_url(
            url,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=3,
            health_check_interval=30,
        )
    return _redis_client


def authenticate_ws_scope(scope) -> tuple[object | None, dict | None]:
    """Validate `?token=<JWT>` query parameter and return `(user, claims)` or `(None, None)`."""
    raw_qs = scope.get("query_string", b"").decode("utf-8", errors="ignore")
    params = parse_qs(raw_qs)
    token_str = (params.get("token") or [""])[0].strip()
    if not token_str:
        # Fallback: Authorization header if supplied by non-browser clients
        for name, val in scope.get("headers") or []:
            if name.lower() == b"authorization":
                decoded = val.decode("utf-8", errors="ignore")
                if decoded.startswith("Bearer "):
                    token_str = decoded.removeprefix("Bearer ").strip()
                break
    if not token_str:
        return None, None

    try:
        token = AccessToken(token_str)
    except TokenError:
        return None, None

    claims = dict(token.payload)
    user_id = claims.get("user_id")
    if not user_id:
        return None, None
    user = User.objects.filter(pk=user_id, is_active=True).first()
    if user is None:
        return None, None
    return user, claims


def max_ws_connections_per_user() -> int:
    from apps.system_config.services import get_config_int

    return get_config_int("ws_max_connections_per_user", 5, minimum=1)
