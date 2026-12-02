"""Production-safe settings with mandatory external secrets and HTTPS."""

import os
from urllib.parse import urlsplit

from .base import *  # noqa: F403

DEBUG = False
SECRET_KEY = read_secret("DJANGO_SECRET_KEY", required=True)  # noqa: F405
ALLOWED_HOSTS = env_csv("DJANGO_ALLOWED_HOSTS")  # noqa: F405
if not ALLOWED_HOSTS:
    raise RuntimeError("DJANGO_ALLOWED_HOSTS must contain at least one production host.")
DATABASES["default"]["PASSWORD"] = read_secret("POSTGRES_PASSWORD", required=True)  # noqa: F405
IAM_JWT_ISSUER = os.environ.get("IAM_JWT_ISSUER", "")
if not IAM_JWT_ISSUER:  # noqa: F405
    raise RuntimeError("IAM_JWT_ISSUER is required in staging and production.")
IAM_JWT_ACTIVE_KID = os.environ.get("IAM_JWT_ACTIVE_KID", "")
IAM_JWT_PRIVATE_KEY_FILE = os.environ.get("IAM_JWT_PRIVATE_KEY_FILE", "")
IAM_JWT_PUBLIC_KEYS_DIR = os.environ.get("IAM_JWT_PUBLIC_KEYS_DIR", "")
if not all((IAM_JWT_ACTIVE_KID, IAM_JWT_PRIVATE_KEY_FILE, IAM_JWT_PUBLIC_KEYS_DIR)):
    raise RuntimeError(
        "IAM_JWT_ACTIVE_KID, IAM_JWT_PRIVATE_KEY_FILE and IAM_JWT_PUBLIC_KEYS_DIR are required."
    )
IAM_OAUTH_ENCRYPTION_KEY = read_secret("IAM_OAUTH_ENCRYPTION_KEY", required=True)  # noqa: F405
IAM_GATEWAY_EVENT_SECRET = read_secret("IAM_GATEWAY_EVENT_SECRET", required=True)  # noqa: F405
if len(IAM_GATEWAY_EVENT_SECRET) < 32:
    raise RuntimeError("IAM_GATEWAY_EVENT_SECRET must contain at least 32 characters.")
IAM_GATEWAY_EVENT_URLS = env_csv("IAM_GATEWAY_EVENT_URLS")  # noqa: F405
if not IAM_GATEWAY_EVENT_URLS:
    raise RuntimeError("IAM_GATEWAY_EVENT_URLS must contain at least one Gateway event endpoint.")
if any(
    urlsplit(url).scheme != "https"
    or not urlsplit(url).netloc
    or urlsplit(url).username
    or urlsplit(url).password
    or urlsplit(url).query
    or urlsplit(url).fragment
    for url in IAM_GATEWAY_EVENT_URLS
):
    raise RuntimeError("IAM_GATEWAY_EVENT_URLS entries must be HTTPS URLs.")
IAM_GOOGLE_CALLBACK_URL = os.environ.get("IAM_GOOGLE_CALLBACK_URL", "")
if not IAM_GOOGLE_CALLBACK_URL.startswith("https://"):
    raise RuntimeError("IAM_GOOGLE_CALLBACK_URL must be an HTTPS URL in production.")
if not all((EMAIL_HOST, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD, DEFAULT_FROM_EMAIL)):  # noqa: F405
    raise RuntimeError(
        "EMAIL_HOST, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD and DEFAULT_FROM_EMAIL are required."
    )

CSRF_TRUSTED_ORIGINS = env_csv("DJANGO_CSRF_TRUSTED_ORIGINS")  # noqa: F405
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", "31536000"))
SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("SECURE_HSTS_INCLUDE_SUBDOMAINS")  # noqa: F405
SECURE_HSTS_PRELOAD = env_bool("SECURE_HSTS_PRELOAD")  # noqa: F405
