"""Celery tasks for telemetry stream consumption."""

from __future__ import annotations

from celery import shared_task

from apps.telemetry.consumers import drain_realtime_stream


@shared_task(name="telemetry.process_realtime_payload")
def process_realtime_payload(batch_size: int | None = None) -> dict:
    """Drain `telemetry:realtime` Redis stream into TimescaleDB `sensor_telemetry`."""
    return drain_realtime_stream(batch_size=batch_size)
