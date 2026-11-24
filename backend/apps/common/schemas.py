"""Shared OpenAPI components for Parsense v1.0."""

from drf_spectacular.utils import OpenApiResponse
from rest_framework import serializers


class ErrorEnvelopeSerializer(serializers.Serializer):
    """Standard error envelope: {"error": "<code>", "detail": "<human>"}."""

    error = serializers.CharField(
        help_text="Stable machine-readable error code, e.g. forbidden, not found."
    )
    detail = serializers.CharField(
        required=False,
        help_text="Human-readable explanation when applicable.",
    )


class ValidationErrorSerializer(serializers.Serializer):
    detail = serializers.CharField(required=False)


ERROR_RESPONSES = {
    400: OpenApiResponse(
        response=ErrorEnvelopeSerializer,
        description="Validation error — malformed input, bad enum, or out-of-range value.",
    ),
    401: OpenApiResponse(
        response=ErrorEnvelopeSerializer,
        description="Unauthenticated — missing, expired, or invalid Bearer token.",
    ),
    403: OpenApiResponse(
        response=ErrorEnvelopeSerializer,
        description="Forbidden — caller role or scope lacks permission for this resource.",
    ),
    404: OpenApiResponse(
        response=ErrorEnvelopeSerializer,
        description="Not found — id unknown or outside the caller's org (never distinguished).",
    ),
}


def error_responses(*codes: int) -> dict:
    """Subset of ERROR_RESPONSES for one view's real verdict set."""
    return {code: ERROR_RESPONSES[code] for code in codes}


BAD_REQUEST_RESPONSE = OpenApiResponse(
    response=ErrorEnvelopeSerializer,
    description="Bad request — validation failed.",
)

CONFLICT_RESPONSE = OpenApiResponse(
    response=ErrorEnvelopeSerializer,
    description="Conflict — state precondition failed.",
)

RATE_LIMITED_RESPONSE = OpenApiResponse(
    response=ErrorEnvelopeSerializer,
    description="Rate limited — retry later.",
)

# Tags MUST match SPECTACULAR_SETTINGS["TAGS"] in config/settings/base.py.
TAG_AUTH = "Authentication"
TAG_ORG = "Org Management"
TAG_DEVICES = "Groups & Sensor Slots"
TAG_TELEMETRY = "Telemetry"
TAG_PROVISIONING = "Provisioning & Commands"
TAG_ALERTS = "Alerts"
TAG_OPS = "Ops & Monitoring"
TAG_PLATFORM = "Platform"
