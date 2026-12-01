"""Local development settings; use SQLite unless PostgreSQL is explicitly configured."""

import os

from .base import *  # noqa: F403
from .base import IAM_OAUTH_ENCRYPTION_KEY as _BASE_OAUTH_ENCRYPTION_KEY

DEBUG = True
SECRET_KEY = read_secret(  # noqa: F405
    "DJANGO_SECRET_KEY",
    default="django-insecure-local-development-only-change-before-sharing",
)
ALLOWED_HOSTS = env_csv("DJANGO_ALLOWED_HOSTS", default="localhost,127.0.0.1,[::1]")  # noqa: F405

if not (os.environ.get("POSTGRES_PASSWORD") or os.environ.get("POSTGRES_PASSWORD_FILE")):
    DATABASES = {  # noqa: F405
        "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}  # noqa: F405
    }

EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "IAM Service <no-reply@localhost>")
IAM_OAUTH_ENCRYPTION_KEY = (
    _BASE_OAUTH_ENCRYPTION_KEY or "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
)
