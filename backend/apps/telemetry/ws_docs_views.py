"""WebSocket protocol docs views (human HTML + machine JSON) for Parsense v1.0."""

from __future__ import annotations

from django.views.generic import TemplateView
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.schemas import TAG_TELEMETRY


class WsDocsView(TemplateView):
    """Human-readable Parsense WebSocket guide (`/api/ws-docs/`)."""

    template_name = "ws_docs.html"


class WsSchemaView(APIView):
    """Machine-readable Parsense WebSocket protocol schema (`/api/ws-schema/`)."""

    permission_classes = [AllowAny]

    @extend_schema(
        tags=[TAG_TELEMETRY],
        operation_id="ws_schema",
        summary="WebSocket protocol schema (JSON)",
        auth=[],
        request=None,
        responses={200: {"type": "object"}},
    )
    def get(self, request):
        return Response(
            {
                "version": "1.0.0",
                "endpoints": [
                    {
                        "name": "slot-telemetry",
                        "path": "/ws/slots/{slot_id}/telemetry?token=<JWT>",
                        "auth": "JWT access token in ?token= query param or Authorization Bearer header.",
                        "description": (
                            "Real-time 1-minute telemetry (`telemetry`) and sub-second Auto-RoC "
                            "burst frames (`live`) scoped to a single SensorSlot."
                        ),
                    },
                    {
                        "name": "org-alerts",
                        "path": "/ws/alerts/?token=<JWT>",
                        "auth": "JWT access token in ?token= query param or Authorization Bearer header.",
                        "description": (
                            "Real-time alert events (`ALERT_TRIGGERED`, `ALERT_ESCALATED`, `ALERT_RESOLVED`) "
                            "filtered strictly to the caller's AccountRoleScope."
                        ),
                    },
                ],
                "close_codes": {
                    "4401": "Unauthenticated (missing/expired/invalid JWT)",
                    "4403": "Forbidden (no active org or outside caller AccountRoleScope)",
                    "4429": "Connection limit exceeded (`ws_max_connections_per_user`)",
                },
                "examples": {
                    "telemetry_reading": {
                        "kind": "telemetry",
                        "slot_id": 4,
                        "unit_id": "SP-260042",
                        "ts": 1763980260,
                        "clock_drift": False,
                        "metrics": {"temp": 24.52, "humidity": 58.1},
                        "err": [],
                    },
                    "telemetry_live": {
                        "kind": "live",
                        "slot_id": 4,
                        "unit_id": "SP-260042",
                        "ts": 1763980270,
                        "st": "ACTIVE",
                        "sid": "s1",
                        "trig": "temp",
                        "d": 1.4,
                        "w": 10,
                        "metrics": {"temp": 26.8, "humidity": 57.4},
                        "err": [],
                    },
                    "alert_event": {
                        "event": "ALERT_TRIGGERED",
                        "alert_id": "6b1f0cbe-2f2f-4a3d-9d1a-6f0b7c1e5a11",
                        "org_id": "9f8c2d34-1a2b-4c3d-8e5f-0a1b2c3d4e5f",
                        "slot_id": 4,
                        "alert_type": "VELOCITY_SPIKE",
                        "severity": "EMERGENCY",
                        "status": "ACTIVE_TIER_1",
                        "tier": 1,
                        "message": "Sustained velocity emergency on temp",
                    },
                },
            }
        )
