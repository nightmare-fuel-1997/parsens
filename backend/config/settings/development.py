"""Development settings for Parsense v1.0."""

import importlib.util
import os

os.environ.setdefault(
    "DATABASE_URL",
    "postgres://parsense_dev:dev_password_only@localhost:5432/parsense_dev",
)

from .base import *  # noqa: F401,F403

DEBUG = True
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]

if importlib.util.find_spec("debug_toolbar"):
    import debug_toolbar  # noqa: F401

    INTERNAL_IPS = ["127.0.0.1"]
    MIDDLEWARE.insert(0, "debug_toolbar.middleware.DebugToolbarMiddleware")  # noqa: F405
    INSTALLED_APPS += ["debug_toolbar", "django_extensions"]  # noqa: F405
