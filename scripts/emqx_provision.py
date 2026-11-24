#!/usr/bin/env python
"""Idempotent EMQX 5.5 built-in-database authn + literal ACL bootstrapper for CI/dev."""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

AUTHN_CHAIN_ID = "password_based:built_in_database"


def subscriber_rules() -> list[dict]:
    return [
        {"permission": "allow", "action": "subscribe", "topic": "+/p/+/t"},
        {"permission": "allow", "action": "subscribe", "topic": "+/p/+/live"},
        {"permission": "allow", "action": "subscribe", "topic": "+/p/+/st"},
        {"permission": "allow", "action": "subscribe", "topic": "d/+/rep"},
        {"permission": "allow", "action": "subscribe", "topic": "d/+/ack"},
    ]


def publisher_rules() -> list[dict]:
    return [
        {"permission": "allow", "action": "publish", "topic": "d/+/cfg"},
        {"permission": "allow", "action": "publish", "topic": "d/+/cmd"},
    ]


def unit_rules(unit_id: str, org_id: str | None = None) -> list[dict]:
    rules = [
        {"permission": "allow", "action": "subscribe", "topic": f"d/{unit_id}/cfg"},
        {"permission": "allow", "action": "subscribe", "topic": f"d/{unit_id}/cmd"},
        {"permission": "allow", "action": "publish", "topic": f"d/{unit_id}/rep"},
        {"permission": "allow", "action": "publish", "topic": f"d/{unit_id}/ack"},
    ]
    if org_id:
        rules.extend(
            [
                {"permission": "allow", "action": "publish", "topic": f"{org_id}/p/{unit_id}/t"},
                {"permission": "allow", "action": "publish", "topic": f"{org_id}/p/{unit_id}/live"},
                {"permission": "allow", "action": "publish", "topic": f"{org_id}/p/{unit_id}/st"},
            ]
        )
    return rules


def _api_request(
    base_url: str,
    auth_header: str | None,
    method: str,
    path: str,
    body=None,
) -> tuple[int, object]:
    url = base_url.rstrip("/") + path
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if auth_header:
        req.add_header("Authorization", auth_header)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            payload = json.loads(raw) if raw else None
        except ValueError:
            payload = raw.decode(errors="replace") if raw else None
        return exc.code, payload


def _basic_header(username: str, password: str) -> str:
    raw = f"{username}:{password}".encode("utf-8")
    return "Basic " + base64.b64encode(raw).decode("ascii")


def _emqx_auth_header(base_url: str, username: str, password: str) -> str:
    """Prefer EMQX API-key HTTP Basic; fall back to /api/v5/login Bearer JWT on 401."""
    basic = _basic_header(username, password)
    st, _ = _api_request(base_url, basic, "GET", "/api/v5/authentication")
    if st != 401:
        return basic
    st_jwt, data = _api_request(
        base_url, None, "POST", "/api/v5/login", {"username": username, "password": password}
    )
    if st_jwt != 200 or not isinstance(data, dict) or not data.get("token"):
        raise RuntimeError(f"EMQX auth failed (Basic 401; /login={st_jwt}): {data}")
    return f"Bearer {data['token']}"


def provision(
    *,
    base_url: str,
    api_user: str = "demo-admin",
    api_pass: str = "dev_password",
    manifest: dict | None = None,
    password: str = "devpass",
) -> dict:
    auth_hdr = _emqx_auth_header(base_url, api_user, api_pass)

    # Ensure built_in_database authn & authz sources + no_match=deny in CI/dev EMQX
    _api_request(
        base_url,
        auth_hdr,
        "POST",
        "/api/v5/authentication",
        {
            "mechanism": "password_based",
            "backend": "built_in_database",
            "password_hash_algorithm": {"name": "bcrypt"},
        },
    )
    st_src, err_src = _api_request(
        base_url,
        auth_hdr,
        "POST",
        "/api/v5/authorization/sources",
        {"type": "built_in_database", "enable": True},
    )
    if st_src not in (200, 201, 204, 400, 409):
        raise RuntimeError(f"EMQX failed adding built_in_database authz source ({st_src}): {err_src}")

    st_del, err_del = _api_request(base_url, auth_hdr, "DELETE", "/api/v5/authorization/sources/file")
    if st_del not in (200, 204, 404):
        raise RuntimeError(f"EMQX failed removing default file authz source ({st_del}): {err_del}")

    st_set, err_set = _api_request(
        base_url,
        auth_hdr,
        "PUT",
        "/api/v5/authorization/settings",
        {"no_match": "deny", "deny_action": "ignore", "cache": {"enable": False}},
    )
    if st_set not in (200, 204):
        raise RuntimeError(f"EMQX failed updating authorization settings ({st_set}): {err_set}")

    users: list[tuple[str, str, list[dict]]] = [
        ("demo-sub", password, subscriber_rules()),
        ("parsense-backend", password, publisher_rules()),
    ]
    if manifest and isinstance(manifest.get("units"), list):
        org_id = manifest.get("org_id")
        for u in manifest["units"]:
            uid = str(u["unit_id"])
            users.append((uid, password, unit_rules(uid, org_id)))
    else:
        users.append(("SP-CI-001", password, unit_rules("SP-CI-001")))

    added = 0
    for uname, pw, rules in users:
        quoted = urllib.parse.quote(uname, safe="")
        st, err_user = _api_request(
            base_url,
            auth_hdr,
            "POST",
            f"/api/v5/authentication/{AUTHN_CHAIN_ID}/users",
            {"user_id": uname, "password": pw},
        )
        if st in (200, 201):
            added += 1
        elif st == 409:
            st_pw, err_pw = _api_request(
                base_url,
                auth_hdr,
                "PUT",
                f"/api/v5/authentication/{AUTHN_CHAIN_ID}/users/{quoted}",
                {"password": pw},
            )
            if st_pw not in (200, 204):
                raise RuntimeError(f"EMQX password update failed for {uname} ({st_pw}): {err_pw}")
        else:
            raise RuntimeError(f"EMQX user create failed for {uname} ({st}): {err_user}")

        st_rule, err_rule = _api_request(
            base_url,
            auth_hdr,
            "PUT",
            f"/api/v5/authorization/sources/built_in_database/rules/users/{quoted}",
            {"username": uname, "rules": rules},
        )
        if st_rule == 404:
            st_rule, err_rule = _api_request(
                base_url,
                auth_hdr,
                "POST",
                "/api/v5/authorization/sources/built_in_database/rules/users",
                [{"username": uname, "rules": rules}],
            )
        if st_rule not in (200, 201, 204):
            raise RuntimeError(f"EMQX ACL rule upsert failed for {uname} ({st_rule}): {err_rule}")

    return {"users": [u[0] for u in users], "added": added}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Provision Parsense EMQX users and literal ACLs")
    parser.add_argument("--base-url", default="http://127.0.0.1:18083")
    parser.add_argument("--api-user", default=os.environ.get("EMQX_API_USER", "demo-admin"))
    parser.add_argument("--api-pass", default=os.environ.get("EMQX_API_PASS", "dev_password"))
    parser.add_argument("--manifest", default=None)
    parser.add_argument("--password", default="devpass")
    args = parser.parse_args(argv)

    manifest = None
    if args.manifest:
        with open(args.manifest, "r", encoding="utf-8") as fh:
            manifest = json.load(fh)

    summary = provision(
        base_url=args.base_url,
        api_user=args.api_user,
        api_pass=args.api_pass,
        manifest=manifest,
        password=args.password,
    )
    print(f"EMQX provisioned: users={summary['users']} (+{summary['added']} new)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
