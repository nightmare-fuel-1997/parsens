"""Production settings for Parsense v1.0 — fail loud at boot."""

import json
import logging
import os

from .base import *  # noqa: F401,F403


class JsonLogFormatter(logging.Formatter):
    """Render structured single-line JSON logs safe for Promtail/Loki ingestion."""

    def format(self, record: logging.LogRecord) -> str:
        doc = {
            "ts": self.formatTime(record, self.datefmt),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            doc["exc"] = self.formatException(record.exc_info)
        return json.dumps(doc, ensure_ascii=False)

DEBUG = False

SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]  # noqa: F405
ALLOWED_HOSTS = [
    h.strip()
    for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "").split(",")
    if h.strip()
]
if not ALLOWED_HOSTS:
    raise RuntimeError("DJANGO_ALLOWED_HOSTS must be set in production")
if not os.environ.get("DATABASE_URL"):
    raise RuntimeError("DATABASE_URL must be set in production")

_allow_http = os.environ.get("DJANGO_ALLOW_HTTP_COOKIES", "False").lower() in ("1", "true", "yes")
SECURE_SSL_REDIRECT = not _allow_http
SECURE_HSTS_SECONDS = 0 if _allow_http else 63072000
SESSION_COOKIE_SECURE = not _allow_http
CSRF_COOKIE_SECURE = not _allow_http
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_REDIRECT_EXEMPT = ["api/v1/metrics/", "api/v1/health/"]
CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "json": {
            "()": JsonLogFormatter,
        },
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "json"},
        "telegram_errors": {
            "class": "apps.monitoring.error_reporting.TelegramErrorLogHandler",
            "level": "ERROR",
        },
    },
    "root": {"handlers": ["console", "telegram_errors"], "level": "INFO"},
}
