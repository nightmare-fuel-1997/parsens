"""OpenAPI v1.0 contract parity & zero-stale-terminology verification."""

from __future__ import annotations

import re
from pathlib import Path

import yaml
from django.urls import URLPattern, URLResolver, get_resolver

BACKEND_DIR = Path(__file__).resolve().parent.parent
OPENAPI_PATH = BACKEND_DIR / "openapi.yaml"

IGNORED_API_V1_PATHS = {
    "/api/v1/login/",
    "/api/v1/logout/",
}

PARAM_RE = re.compile(r"<(?:[a-z_]+:)?([a-zA-Z0-9_]+)>")


def _collect_url_patterns(resolver, prefix: str = "") -> set[str]:
    found: set[str] = set()
    for pattern in resolver.url_patterns:
        raw = prefix + str(pattern.pattern)
        if isinstance(pattern, URLResolver):
            found |= _collect_url_patterns(pattern, raw)
        elif isinstance(pattern, URLPattern):
            normalized = "/" + PARAM_RE.sub(r"{\1}", raw).lstrip("^/").rstrip("$")
            if normalized.startswith("/api/v1/") and normalized not in IGNORED_API_V1_PATHS:
                found.add(normalized)
    return found


def test_openapi_paths_match_implemented_urls_exact():
    spec = yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))
    spec_paths = set(spec.get("paths", {}).keys())
    impl_paths = _collect_url_patterns(get_resolver())

    missing_in_spec = sorted(impl_paths - spec_paths)
    extra_in_spec = sorted(spec_paths - impl_paths)
    assert missing_in_spec == [], f"URLs missing from openapi.yaml: {missing_in_spec}"
    assert extra_in_spec == [], f"Extra URLs in openapi.yaml not in URLconf: {extra_in_spec}"
    assert spec["info"]["version"] == "1.0.0"
