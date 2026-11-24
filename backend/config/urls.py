"""Root URL configuration for Parsense v1.0."""

from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularRedocView,
    SpectacularSwaggerView,
)

from apps.telemetry.ws_docs_views import WsDocsView, WsSchemaView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include("rest_framework.urls", namespace="rest_framework")),
    path("api/v1/", include("apps.accounts.urls")),
    path("api/v1/", include("apps.devices.urls")),
    path("api/v1/", include("apps.telemetry.urls")),
    path("api/v1/", include("apps.provisioning.urls")),
    path("api/v1/", include("apps.alerts.urls")),
    path("api/v1/", include("apps.monitoring.urls")),
    path("api/v1/", include("apps.monitoring.urls_ops")),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("api/redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
    path("api/ws-docs/", WsDocsView.as_view(), name="ws-docs"),
    path("api/ws-schema/", WsSchemaView.as_view(), name="ws-schema"),
]
