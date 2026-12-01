"""Fast, isolated settings for automated tests."""

from .base import *  # noqa: F403

DEBUG = False
SECRET_KEY = "test-only-not-for-deployment"
IAM_JWT_EPHEMERAL = True
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
