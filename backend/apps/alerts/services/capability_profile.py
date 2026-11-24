"""Capability check ensuring alert evaluation honors auto-discovered slot metrics."""

from __future__ import annotations

from apps.devices.models import SensorSlot

ALWAYS_SUPPORTED = frozenset({"temp", "humidity"})


def metric_enabled_for_slot(
    slot_id: int,
    metric_code: str,
    *,
    supported_metrics: list[str] | None = None,
) -> bool:
    if metric_code in ALWAYS_SUPPORTED:
        return True
    if supported_metrics is not None:
        return metric_code in supported_metrics
    metrics = (
        SensorSlot.objects.filter(pk=slot_id).values_list("supported_metrics", flat=True).first()
    )
    if not metrics:
        return False
    return metric_code in metrics
