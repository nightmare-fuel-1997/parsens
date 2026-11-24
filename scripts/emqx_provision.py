#!/usr/bin/env python
"""Idempotent EMQX 5.5 built-in-database authn + literal ACL bootstrapper for CI/dev."""

from __future__ import annotations

import argparse
import json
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
    token: str | None,
    method: str,
    path: str,
    body=None,
) -> tuple[int, object]:
    url = base_url.rstrip("/") + path
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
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


def _emqx_jwt(base_url: str, username: str, password: str) -> str:
    st, data = _api_request(
        base_url, None, "POST", "/api/v5/login", {"username": username, "password": password}
    )
    if st != 200 or not isinstance(data, dict) or not data.get("token"):
        raise RuntimeError(f"EMQX login failed ({st}): {data}")
    return str(data["token"])


def provision(
    *,
    base_url: str,
    api_user: str = "admin",
    api_pass: str = "dev_password",
    manifest: dict | None = None,
    password: str = "devpass",
) -> dict:
    token = _emqx_jwt(base_url, api_user, api_pass)

    # Ensure built_in_database password chain exists in CI/dev EMQX
    _api_request(
        base_url,
        token,
        "POST",
        "/api/v5/authentication",
        {
            "mechanism": "password_based",
            "backend": "built_in_database",
            "password_hash_algorithm": {"name": "bcrypt"},
        },
    )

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
        st, _ = _api_request(
            base_url,
            token,
            "POST",
            f"/api/v5/authentication/{AUTHN_CHAIN_ID}/users",
            {"user_id": uname, "password": pw},
        )
        if st in (200, 201):
            added += 1
        _api_request(
            base_url,
            token,
            "PUT",
            "/api/v5/authorization/sources/built_in_database/rules/users/"
            + urllib.parse.quote(uname, safe=""),
            rules,
        )

    return {"users": [u[0] for u in users], "added": added}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Provision Parsense EMQX users and literal ACLs")
    parser.add_argument("--base-url", default="http://127.0.0.1:18083")
    parser.add_argument("--api-user", default="admin")
    parser.add_argument("--api-pass", default="dev_password")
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
