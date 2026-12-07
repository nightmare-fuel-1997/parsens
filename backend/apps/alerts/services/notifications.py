"""Pluggable NotificationDispatcher sending WS frames + async Celery `notifications` tasks."""

from __future__ import annotations

import logging
from typing import Callable

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer

logger = logging.getLogger(__name__)

_adapters: list[Callable[[dict], None]] = []


def register_adapter(fn: Callable[[dict], None]) -> None:
    """Register a custom SMS/Push/Webhook delivery adapter."""
    if fn not in _adapters:
        _adapters.append(fn)


def clear_adapters() -> None:
    _adapters.clear()


class NotificationDispatcher:
    """Push alert events over Channels WebSocket and Celery `notifications` queue."""

    @staticmethod
    def dispatch(
        *,
        org_id: str,
        slot_id: int,
        alert_id: str,
        alert_type: str,
        severity: str,
        status: str,
        message: str,
        tier: int = 1,
        recipients: list[dict] | None = None,
        event: str = "ALERT_TRIGGERED",
    ) -> dict:
        ws_payload = {
            "event": event,
            "alert_id": str(alert_id),
            "org_id": str(org_id),
            "slot_id": slot_id,
            "alert_type": alert_type,
            "severity": severity,
            "status": status,
            "tier": tier,
            "message": message,
        }

        ws_sent = False
        try:
            channel_layer = get_channel_layer()
            if channel_layer is not None:
                async_to_sync(channel_layer.group_send)(
                    f"alerts_{org_id}",
                    {"type": "alert.event", "payload": ws_payload},
                )
                ws_sent = True
        except Exception:
            logger.warning("WS alert broadcast failed", exc_info=True)

        task_payload = {
            **ws_payload,
            "recipients": recipients or [],
        }

        for adapter in list(_adapters):
            try:
                adapter(task_payload)
            except Exception:
                logger.exception("Notification adapter raised")

        queued = False
        try:
            from apps.alerts.tasks import dispatch_notification

            dispatch_notification.delay(task_payload)
            queued = True
        except Exception:
            logger.warning("Celery dispatch_notification unavailable", exc_info=True)

        return {"ws_sent": ws_sent, "queued": queued, "recipient_count": len(recipients or [])}
