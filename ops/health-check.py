#!/usr/bin/env python
"""Parsense HTTP health and API readiness check (env-driven, zero hardcoded IPs)."""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request


def main() -> int:
    base_url = os.environ.get("PARSENSE_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
    url = f"{base_url}/api/v1/health/"
    try:
        with urllib.request.urlopen(url, timeout=5.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            print(f"OK ({resp.status}): {data}")
            return 0 if data.get("status") == "ok" else 1
    except urllib.error.HTTPError as exc:
        print(f"HTTP {exc.code}: {exc.read().decode(errors='replace')}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"UNREACHABLE ({url}): {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
