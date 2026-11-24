"""WebSocket URL routing for Parsense v1.0."""

from django.urls import re_path

from apps.telemetry.ws_consumer import OrgAlertConsumer, SlotTelemetryConsumer

websocket_urlpatterns = [
    # ?token=<JWT> — browser WebSockets pass JWT in query string
    re_path(
        r"^ws/slots/(?P<slot_id>\d+)/telemetry$",
        SlotTelemetryConsumer.as_asgi(),
    ),
    re_path(
        r"^ws/alerts/$",
        OrgAlertConsumer.as_asgi(),
    ),
]
