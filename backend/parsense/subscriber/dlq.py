"""Dead-Letter Queue (Redis Stream `telemetry:dead_letter`) writer."""

from __future__ import annotations

import time

DLQ_STREAM = "telemetry:dead_letter"
DLQ_MAXLEN = 10000


def write_dlq(
    redis_client,
    *,
    reason: str,
    topic: str,
    payload_raw: bytes | str,
    org_id: str = "",
    unit_id: str = "",
) -> str:
    """Quarantine malformed or unroutable MQTT payloads before sending PUBACK."""
    if isinstance(payload_raw, bytes):
        raw_text = payload_raw.decode("utf-8", errors="replace")[:2048]
    else:
        raw_text = str(payload_raw)[:2048]

    return str(
        redis_client.xadd(
            DLQ_STREAM,
            {
                "reason": str(reason)[:120],
                "topic": str(topic)[:255],
                "org_id": str(org_id),
                "unit_id": str(unit_id),
                "raw": raw_text,
                "quarantined_at": str(int(time.time())),
            },
            maxlen=DLQ_MAXLEN,
            approximate=True,
        )
    )
