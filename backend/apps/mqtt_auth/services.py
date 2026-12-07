"""MQTT credential hashing, ACL rule builders (7 literal Parsense rules), and EMQX sync."""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request

from django.db import transaction
from django.utils import timezone

from apps.mqtt_auth.models import MqttAclRule, MqttDeviceCredential

logger = logging.getLogger(__name__)

STALE_ROTATION_HOURS = 24
AUTHN_CHAIN_ID = "password_based:built_in_database"

_emqx_token: dict[str, str | None] = {"value": None}
_builtin_chain: dict[str, bool | None] = {"known": None}


def hash_password(raw: str) -> str:
    """bcrypt $2b$ hash required by EMQX PostgreSQL password verification."""
    import bcrypt

    return bcrypt.hashpw(raw.encode("utf-8"), bcrypt.gensalt()).decode("ascii")


def verify_password(raw: str, stored: str) -> bool:
    if not stored:
        return False
    if stored.startswith(("bcrypt_sha256$", "pbkdf2_", "argon2")):
        from django.contrib.auth.hashers import check_password

        return check_password(raw, stored)
    try:
        import bcrypt

        return bcrypt.checkpw(raw.encode("utf-8"), stored.encode("ascii"))
    except (ValueError, TypeError):
        return False


def unit_config_payload(unit, slot, credential: MqttDeviceCredential | None) -> dict:
    """Config summary returned over REST to platform installers / diagnostics."""
    return {
        "unit_id": unit.unit_id,
        "slot_id": slot.id if slot else None,
        "org_id": str(slot.org_id) if slot else None,
        "provisioning_status": slot.provisioning_status if slot else None,
        "mqtt": {
            "host": os.environ.get("EMQX_HOST", "127.0.0.1"),
            "port": int(os.environ.get("EMQX_PORT", "1883")),
            "tls": os.environ.get("EMQX_TLS", "0") == "1",
        },
        "credential": {
            "username": credential.username if credential else unit.unit_id,
            "is_active": bool(credential.is_active) if credential else False,
            "rotation_pending": bool(credential and credential.pending_password_hash),
        },
    }


def _emqx_base_url() -> str:
    return os.environ.get("EMQX_API_URL", "http://emqx:18083").rstrip("/")


def _emqx_login() -> str | None:
    username = (
        os.environ.get("EMQX_DASHBOARD_USER")
        or os.environ.get("EMQX_API_USER")
        or "admin"
    )
    password = (
        os.environ.get("EMQX_DASHBOARD_PASSWORD")
        or os.environ.get("EMQX_API_PASSWORD")
        or "public"
    )
    req = urllib.request.Request(
        _emqx_base_url() + "/api/v5/login",
        data=json.dumps({"username": username, "password": password}).encode(),
        method="POST",
    )
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            data = json.loads(resp.read().decode())
            _emqx_token["value"] = data.get("token")
            return _emqx_token["value"]
    except Exception:
        return None


def _emqx_request(method: str, path: str, body=None, timeout: float = 3.0) -> tuple[int, object]:
    token = _emqx_token["value"] or _emqx_login()
    if token is None:
        return 0, None

    def _do(jwt: str):
        url = _emqx_base_url() + path
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", f"Bearer {jwt}")
        if body is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                return resp.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                payload = json.loads(raw) if raw else None
            except ValueError:
                payload = raw.decode(errors="replace") if raw else None
            return exc.code, payload
        except OSError:
            return 0, None

    status, payload = _do(token)
    if status == 401:
        _emqx_token["value"] = None
        token = _emqx_login()
        if token is not None:
            return _do(token)
    return status, payload


def _rules_endpoint(username: str) -> str:
    import urllib.parse

    return (
        "/api/v5/authorization/sources/built_in_database/rules/users/"
        + urllib.parse.quote(username, safe="")
    )


def _users_endpoint(username: str | None = None) -> str:
    import urllib.parse

    base = f"/api/v5/authentication/{AUTHN_CHAIN_ID}/users"
    if username is None:
        return base
    return base + "/" + urllib.parse.quote(username, safe="")


def builtin_chain_exists() -> bool:
    if _builtin_chain["known"] is None:
        status, payload = _emqx_request("GET", "/api/v5/authentication")
        if status != 200:
            return False
        chains = payload if isinstance(payload, list) else [payload]
        ids = {c.get("id") for c in chains if isinstance(c, dict)}
        _builtin_chain["known"] = AUTHN_CHAIN_ID in ids
    return bool(_builtin_chain["known"])


def ensure_unit_user(username: str, plaintext: str) -> bool:
    if not builtin_chain_exists():
        return True
    status, _ = _emqx_request("POST", _users_endpoint(), {"user_id": username, "password": plaintext})
    return status in (200, 201, 409)


def update_unit_password(username: str, plaintext: str) -> bool:
    if not builtin_chain_exists():
        return True
    status, _ = _emqx_request("PUT", _users_endpoint(username), {"password": plaintext})
    if status == 200:
        return True
    if status == 404:
        return ensure_unit_user(username, plaintext)
    return False


# ---------------------------------------------------------------------------
# Literal Parsense ACL Rules (4 device lane + 3 tenant lane = 7 total)
# ---------------------------------------------------------------------------


def bootstrap_acl_rule_items(unit_id: str) -> list[dict]:
    """The 4 factory-time device-lane rules for an unbound `DeviceUnit`."""
    from apps.provisioning import topics

    return [
        {"topic": topics.desired_cfg_topic(unit_id), "permission": "allow", "action": "subscribe"},
        {"topic": topics.command_topic(unit_id), "permission": "allow", "action": "subscribe"},
        {"topic": topics.reported_topic(unit_id), "permission": "allow", "action": "publish"},
        {"topic": topics.command_ack_topic(unit_id), "permission": "allow", "action": "publish"},
    ]


def tenant_acl_rule_items(org_id: str, unit_id: str) -> list[dict]:
    """The 3 organization-scoped telemetry & LWT rules added once a unit is bound."""
    from apps.provisioning import topics

    org_str = str(org_id)
    return [
        {"topic": topics.telemetry_topic(org_str, unit_id), "permission": "allow", "action": "publish"},
        {"topic": topics.live_topic(org_str, unit_id), "permission": "allow", "action": "publish"},
        {"topic": topics.status_topic(org_str, unit_id), "permission": "allow", "action": "publish"},
    ]


def canonical_unit_acl_rules(unit_id: str, org_id: str | None = None) -> list[dict]:
    """4 rules unbound, 7 rules bound (zero wildcards)."""
    rules = bootstrap_acl_rule_items(unit_id)
    if org_id:
        rules = rules + tenant_acl_rule_items(str(org_id), unit_id)
    return rules


def _push_unit_acls_to_emqx(unit_id: str, rules: list[dict]) -> bool:
    if not builtin_chain_exists():
        return True
    status, _ = _emqx_request(
        "PUT",
        _rules_endpoint(unit_id),
        {"username": unit_id, "rules": rules},
    )
    if status == 404:
        status, _ = _emqx_request(
            "POST",
            "/api/v5/authorization/sources/built_in_database/rules/users",
            [{"username": unit_id, "rules": rules}],
        )
    ok = status in (200, 201, 204)
    if not ok:
        logger.warning("EMQX ACL push failed for unit=%s status=%s", unit_id, status)
    return ok


def _delete_unit_acls_from_emqx(unit_id: str) -> bool:
    if not builtin_chain_exists():
        return True
    status, _ = _emqx_request("DELETE", _rules_endpoint(unit_id))
    ok = status in (200, 204, 404)
    if not ok:
        logger.warning("EMQX ACL delete failed for unit=%s status=%s", unit_id, status)
    return ok


def sync_unit_acls(unit_id: str, org_id: str | None = None) -> dict:
    """Persist literal ACL rows in `mqtt_acl_rules` and push post-commit if EMQX built-in-DB is active."""
    rules = canonical_unit_acl_rules(unit_id, org_id=org_id)
    with transaction.atomic():
        MqttAclRule.objects.filter(username=unit_id).delete()
        MqttAclRule.objects.bulk_create(
            [
                MqttAclRule(
                    username=unit_id,
                    topic=r["topic"],
                    permission=r["permission"],
                    action=r["action"],
                )
                for r in rules
            ]
        )
        transaction.on_commit(lambda uid=unit_id, rlist=rules: _push_unit_acls_to_emqx(uid, rlist))
    return {"synced": len(rules), "reachable": True}


def revoke_unit_acls(unit_id: str, *, keep_device_lane: bool = False) -> dict:
    """Revoke all ACLs (or keep only the 4 factory device-lane rules on suspend/unbind)."""
    if keep_device_lane:
        return sync_unit_acls(unit_id, org_id=None)

    with transaction.atomic():
        deleted_count, _ = MqttAclRule.objects.filter(username=unit_id).delete()
        transaction.on_commit(lambda uid=unit_id: _delete_unit_acls_from_emqx(uid))
    return {"revoked": deleted_count, "reachable": True}


def stage_rotation(credential: MqttDeviceCredential, new_plaintext: str) -> MqttDeviceCredential:
    credential.pending_password_hash = hash_password(new_plaintext)
    credential.pending_since = timezone.now()
    credential.save(update_fields=["pending_password_hash", "pending_since"])
    return credential


def commit_pending_rotation(credential: MqttDeviceCredential, presented_plaintext: str) -> bool:
    if not credential.pending_password_hash:
        return False
    if not verify_password(presented_plaintext, credential.pending_password_hash):
        return False
    now = timezone.now()
    credential.password_hash = credential.pending_password_hash
    credential.pending_password_hash = None
    credential.pending_since = None
    credential.last_rotated_at = now
    credential.save(
        update_fields=[
            "password_hash",
            "pending_password_hash",
            "pending_since",
            "last_rotated_at",
        ]
    )
    update_unit_password(credential.username, presented_plaintext)
    return True
