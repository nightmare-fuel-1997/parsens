"""Base settings for Parsense v1.0 — shared truth across dev/test/prod."""

import os
from datetime import timedelta
from pathlib import Path
from urllib.parse import unquote, urlparse, urlunparse

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = False
ALLOWED_HOSTS: list[str] = []


def _database_from_url(url: str) -> dict:
    """Translate postgres://user:pass@host:port/dbname into Django DATABASES."""
    parsed = urlparse(url)
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(parsed.path.lstrip("/")),
        "USER": unquote(parsed.username or ""),
        "PASSWORD": unquote(parsed.password or ""),
        "HOST": parsed.hostname or "localhost",
        "PORT": str(parsed.port or 5432),
        "CONN_MAX_AGE": int(os.environ.get("DJANGO_CONN_MAX_AGE", "60")),
        "CONN_HEALTH_CHECKS": True,
    }


DATABASE_URL = os.environ.get("DATABASE_URL")
DATABASES = {"default": _database_from_url(DATABASE_URL)} if DATABASE_URL else {}

DATABASE_ADMIN_URL = os.environ.get("DATABASE_ADMIN_URL")
if DATABASE_ADMIN_URL:
    DATABASES["admin"] = _database_from_url(DATABASE_ADMIN_URL)


def _argon2_installed() -> bool:
    try:
        import argon2  # noqa: F401

        return True
    except ImportError:
        return False


def _redis_db_url(base_url: str, db: int) -> str:
    """Replace any existing Redis DB path cleanly without appending `/db` twice."""
    parsed = urlparse(base_url)
    return urlunparse(parsed._replace(path=f"/{db}"))


# Redis logical DB split: db0=Celery broker/results, db1=Django cache, db2=Channels WS
REDIS_URL = os.environ.get("REDIS_URL", "redis://:dev_redis_password@localhost:6379")

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": _redis_db_url(REDIS_URL, 1),
    }
}

INSTALLED_APPS = [
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "django_celery_beat",
    "apps.accounts",
    "apps.tenants",
    "apps.devices",
    "apps.telemetry",
    "apps.alerts",
    "apps.mqtt_auth",
    "apps.provisioning",
    "apps.auditing",
    "apps.system_config",
    "apps.monitoring",
]

AUTH_USER_MODEL = "accounts.User"

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "apps.monitoring.middleware.ErrorReportingMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.tenants.middleware.TenantOrgMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

DATA_UPLOAD_MAX_MEMORY_SIZE = 12 * 1024 * 1024
MEDIA_ROOT = BASE_DIR.parent / "media"
MEDIA_URL = "/media/"

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher"
    if _argon2_installed()
    else "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.BCryptSHA256PasswordHasher",
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Tehran"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR.parent / "static"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.accounts.authentication.CachedJWTAuthentication",
    ],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "apps.monitoring.error_reporting.drf_exception_handler",
    "NUM_PROXIES": 1,
    "DEFAULT_THROTTLE_RATES": {
        "auth_strict": "3/min",
        "auth_login": "60/min",
        "otp_request": "5/min",
        "otp_verify": "10/min",
        "client_errors": "20/min",
    },
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": False,
    "BLACKLIST_AFTER_ROTATION": False,
    "AUTH_HEADER_TYPES": ("Bearer",),
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Parsense Environmental Monitoring API",
    "DESCRIPTION": (
        "Multi-tenant B2B IoT REST API for Parsense environmental monitoring "
        "(temperature, humidity, auto-discovered pressure).\n\n"
        "Authentication: Dual auth via Bearer JWT (email/phone/username + password, "
        "or email/SMS OTP) with multi-org switching (`POST /api/v1/auth/switch-org/`). "
        "Platform staff logins enforce TOTP MFA and audited sessions.\n\n"
        "Roles: `owner` > `operator` (scoped) > `viewer` (read-only, scoped).\n\n"
        "MQTT Device Protocol: Self-contained STM32+4G sensor packs over MQTT 3.1.1 "
        "with strict 1.5 KB wire buffer compliance (<250 B normal payloads).\n\n"
        "WebSocket live docs: `/api/ws-docs/` + `/api/ws-schema/`."
    ),
    "VERSION": "1.0.0",
    "CONTACT": {"name": "Parsense Platform Team"},
    "LICENSE": {"name": "Proprietary — Parsense"},
    "SERVERS": [{"url": "/", "description": "Current Parsense server"}],
    "SERVE_INCLUDE_SCHEMA": False,
    "SERVE_PERMISSIONS": ["rest_framework.permissions.AllowAny"],
    "SECURITY": [{"BearerAuth": []}],
    "TAGS": [
        {"name": "Authentication", "description": "Dual login (password / OTP), token refresh, multi-org switch, MFA, sessions."},
        {"name": "Org Management", "description": "Owner-exclusive member management, roles, and group/slot scopes."},
        {"name": "Groups & Sensor Slots", "description": "Sensor groups, logical monitoring slots, hardware history & swap, photos."},
        {"name": "Telemetry", "description": "Raw 1-minute readings, hourly aggregates, Live Auto-RoC, metric catalog, Jalali CSV/Excel export."},
        {"name": "Provisioning & Commands", "description": "Factory DeviceUnits, installation requests/jobs, desired config, commands (DIAG/REBOOT/REFRESH_CFG)."},
        {"name": "Alerts", "description": "Thresholds, profiles, alerts feed, ack, maintenance mutes, subscriptions, escalation, exports."},
        {"name": "Ops & Monitoring", "description": "Health, status, Prometheus metrics, audit logs, daily reconciliation, password change."},
        {"name": "Platform", "description": "Platform staff org provisioning, support sessions, factory device inventory & installer jobs."},
    ],
    "COMPONENT_SPLIT_REQUEST": True,
    "POSTPROCESSING_HOOKS": [
        "apps.common.schema_hooks.add_metrics_scrape_path",
    ],
}

CELERY_BROKER_URL = _redis_db_url(REDIS_URL, 0)
CELERY_RESULT_BACKEND = _redis_db_url(REDIS_URL, 0)
CELERY_TIMEZONE = "Asia/Tehran"
CELERY_TASK_ROUTES = {
    "telemetry.*": {"queue": "telemetry_realtime"},
    "alerts.dispatch_notification": {"queue": "notifications"},
    "alerts.*": {"queue": "alerts"},
    "auditing.*": {"queue": "audit"},
    "provisioning.*": {"queue": "provisioning"},
}

_crontab = __import__("celery.schedules", fromlist=["crontab"]).crontab

CELERY_BEAT_SCHEDULE = {
    "alerts-daily-thresholds": {
        "task": "alerts.cache_daily_thresholds",
        "schedule": _crontab(hour=0, minute=0),
        "options": {"queue": "alerts"},
    },
    "telemetry-realtime-drain-kick": {
        "task": "telemetry.process_realtime_payload",
        "schedule": 2.0,
        "options": {"queue": "telemetry_realtime", "expires": 5},
    },
    "alerts-escalation-sweep": {
        "task": "alerts.escalate_alerts",
        "schedule": 120.0,
        "options": {"queue": "alerts", "expires": 110},
    },
    "alerts-los-watchdog": {
        "task": "alerts.los_watchdog_sweep",
        "schedule": 60.0,
        "options": {"queue": "alerts", "expires": 55},
    },
    "monitoring-beat-heartbeat": {
        "task": "monitoring.beat_heartbeat",
        "schedule": 60.0,
        "options": {"queue": "alerts", "expires": 55},
    },
    "provisioning-config-convergence-sweep": {
        "task": "provisioning.sweep_config_convergence",
        "schedule": 60.0,
        "options": {"queue": "provisioning", "expires": 55},
    },
    "provisioning-command-expiry-sweep": {
        "task": "provisioning.sweep_command_expiry",
        "schedule": 60.0,
        "options": {"queue": "provisioning", "expires": 55},
    },
    "monitoring-build-org-usage": {
        "task": "monitoring.build_org_usage",
        "schedule": _crontab(hour=1, minute=10),
        "options": {"queue": "celery"},
    },
    "aggregates-build-metric-hourly": {
        "task": "aggregates.build_metric_hourly",
        "schedule": 1800.0,
        "options": {"queue": "celery", "expires": 1700},
    },
    "aggregates-build-metric-daily": {
        "task": "aggregates.build_metric_daily",
        "schedule": _crontab(hour=0, minute=30),
        "options": {"queue": "celery"},
    },
    "aggregates-build-alert-stats": {
        "task": "aggregates.build_alert_stats",
        "schedule": _crontab(hour=0, minute=50),
        "options": {"queue": "celery"},
    },
    "aggregates-build-slot-uptime": {
        "task": "aggregates.build_slot_uptime",
        "schedule": _crontab(hour=1, minute=0),
        "options": {"queue": "celery"},
    },
}

CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
            "hosts": [
                {
                    "address": _redis_db_url(REDIS_URL, 2),
                    "socket_connect_timeout": 2,
                    "socket_timeout": 15,
                    "socket_keepalive": True,
                    "health_check_interval": 30,
                }
            ]
        },
    }
}

# Telegram agent-ready error reporting (opt-in via bot token + chat id)
TELEGRAM_ERROR_REPORTING_ENABLED = os.environ.get("TELEGRAM_ERROR_REPORTING_ENABLED", "")
TELEGRAM_ERROR_BOT_TOKEN = os.environ.get("TELEGRAM_ERROR_BOT_TOKEN", "")
TELEGRAM_ERROR_CHAT_ID = os.environ.get("TELEGRAM_ERROR_CHAT_ID", "")
TELEGRAM_ERROR_THREAD_ID = os.environ.get("TELEGRAM_ERROR_THREAD_ID", "")
TELEGRAM_API_BASE_URL = os.environ.get("TELEGRAM_API_BASE_URL", "https://api.telegram.org")
TELEGRAM_PROXY_URL = os.environ.get("TELEGRAM_PROXY_URL", "")
TELEGRAM_ERROR_DEDUP_SEC = int(os.environ.get("TELEGRAM_ERROR_DEDUP_SEC", "60") or 60)
TELEGRAM_ERROR_MAX_PER_MIN = int(os.environ.get("TELEGRAM_ERROR_MAX_PER_MIN", "20") or 20)
TELEGRAM_ERROR_TIMEOUT_SEC = float(os.environ.get("TELEGRAM_ERROR_TIMEOUT_SEC", "5.0") or 5.0)
PARSENSE_ENV = os.environ.get("PARSENSE_ENV", "")
PARSENSE_SERVICE_NAME = os.environ.get("PARSENSE_SERVICE_NAME", "")
PARSENSE_RELEASE = os.environ.get("PARSENSE_RELEASE", "") or os.environ.get("PARSENSE_TAG", "")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {"class": "logging.StreamHandler"},
        "telegram_errors": {
            "class": "apps.monitoring.error_reporting.TelegramErrorLogHandler",
            "level": "ERROR",
        },
    },
    "root": {"handlers": ["console", "telegram_errors"], "level": "INFO"},
}
