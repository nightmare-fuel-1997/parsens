"""MQTT topic parsers and subscription filter constants for Parsense subscriber."""

from __future__ import annotations

import re

SUBSCRIPTIONS = (
    ("$share/telemetry_workers/+/p/+/t", 1),
    ("$share/telemetry_workers/+/p/+/live", 1),
    ("$share/telemetry_workers/+/p/+/st", 1),
    ("$share/telemetry_workers/d/+/rep", 1),
    ("$share/telemetry_workers/d/+/ack", 1),
)

_RE_TELEMETRY = re.compile(r"^(?P<org_id>[0-9a-fA-F-]{36})/p/(?P<unit_id>[A-Za-z0-9_.-]+)/t$")
_RE_LIVE = re.compile(r"^(?P<org_id>[0-9a-fA-F-]{36})/p/(?P<unit_id>[A-Za-z0-9_.-]+)/live$")
_RE_STATUS = re.compile(r"^(?P<org_id>[0-9a-fA-F-]{36})/p/(?P<unit_id>[A-Za-z0-9_.-]+)/st$")
_RE_REPORTED = re.compile(r"^d/(?P<unit_id>[A-Za-z0-9_.-]+)/rep$")
_RE_ACK = re.compile(r"^d/(?P<unit_id>[A-Za-z0-9_.-]+)/ack$")


def parse_topic(topic: str) -> dict | None:
    """Classify an incoming MQTT topic into its Parsense lane and IDs."""
    for kind, pattern in (
        ("telemetry", _RE_TELEMETRY),
        ("live", _RE_LIVE),
        ("status", _RE_STATUS),
        ("reported", _RE_REPORTED),
        ("ack", _RE_ACK),
    ):
        match = pattern.match(topic or "")
        if match:
            out = {"kind": kind}
            out.update(match.groupdict())
            return out
    return None
