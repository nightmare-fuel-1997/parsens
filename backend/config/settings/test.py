"""Test settings for Parsense v1.0 — fast, hermetic, honest."""

import os
import tempfile
from pathlib import Path

from .base import *  # noqa: F401,F403
from .base import _database_from_url  # noqa: F401

DEBUG = True
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "test"]

SECRET_KEY = "test-only-insecure-key-0123456789abcdef!"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # noqa: F405

CELERY_TASK_ALWAYS_EAGER = True
CELERY_EAGER_PROPAGATES = True
TELEGRAM_ERROR_REPORTING_ENABLED = False

MEDIA_ROOT = Path(tempfile.gettempdir()) / "parsense-test-media"


class DisableMigrations:
    """Skip migration history when running fast model-state suites (--nomigrations)."""

    def __contains__(self, item):
        return True

    def __getitem__(self, item):
        return None


MIGRATION_MODULES = DisableMigrations()

if os.environ.get("DATABASE_URL"):
    DATABASES = {"default": _database_from_url(os.environ["DATABASE_URL"])}  # noqa: F405
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": ":memory:",
        }
    }
