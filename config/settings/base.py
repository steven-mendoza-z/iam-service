"""Shared settings. Environment-specific modules choose safe defaults and overrides."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]


def read_secret(name: str, *, required: bool = False, default: str | None = None) -> str | None:
    """Read a secret from a mounted file, falling back to an environment variable."""
    file_path = os.environ.get(f"{name}_FILE")
    value = (
        Path(file_path).read_text(encoding="utf-8").strip() if file_path else os.environ.get(name)
    )
    if value:
        return value
    if required:
        raise RuntimeError(f"Required secret is missing: set {name}_FILE or {name}.")
    return default


def env_bool(name: str, *, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized not in {"true", "false", "1", "0", "yes", "no"}:
        raise RuntimeError(f"{name} must be a boolean value.")
    return normalized in {"true", "1", "yes"}


def env_csv(name: str, *, default: str = "") -> list[str]:
    return [part.strip() for part in os.environ.get(name, default).split(",") if part.strip()]


SECRET_KEY = read_secret("DJANGO_SECRET_KEY", default="base-settings-only-not-for-deployment")
DEBUG = False
ALLOWED_HOSTS = env_csv("DJANGO_ALLOWED_HOSTS")

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "rest_framework",
    "apps.platforms.apps.PlatformsConfig",
    "apps.accounts.apps.AccountsConfig",
    "apps.tenants.apps.TenantsConfig",
    "apps.roles.apps.RolesConfig",
    "apps.authentication.apps.AuthenticationConfig",
    "apps.tokens.apps.TokensConfig",
    "apps.notifications.apps.NotificationsConfig",
    "apps.audit.apps.AuditConfig",
    "apps.common.apps.CommonConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "apps.common.middleware.RequestIdMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
            ],
        },
    },
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "iam_service"),
        "USER": os.environ.get("POSTGRES_USER", "iam_service"),
        "PASSWORD": read_secret("POSTGRES_PASSWORD", default=""),
        "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": int(os.environ.get("DATABASE_CONN_MAX_AGE", "60")),
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {"connect_timeout": 5},
    }
}

AUTH_USER_MODEL = "accounts.PlatformUser"
AUTHENTICATION_BACKENDS = ["apps.authentication.backends.PlatformAuthenticationBackend"]
# Email is only unique together with platform; the custom backend always requires platform scope.
SILENCED_SYSTEM_CHECKS = ["auth.E003", "auth.W004"]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
]

IAM_ACCESS_TOKEN_TTL_SECONDS = int(os.environ.get("IAM_ACCESS_TOKEN_TTL_SECONDS", "900"))
IAM_GATEWAY_EVENT_SECRET = read_secret("IAM_GATEWAY_EVENT_SECRET", default="")
IAM_GATEWAY_EVENT_URLS = env_csv("IAM_GATEWAY_EVENT_URLS")
IAM_GATEWAY_EVENT_TIMEOUT_SECONDS = int(os.environ.get("IAM_GATEWAY_EVENT_TIMEOUT_SECONDS", "5"))
IAM_SESSION_TTL_SECONDS = int(os.environ.get("IAM_SESSION_TTL_SECONDS", str(30 * 24 * 60 * 60)))
IAM_JWT_ISSUER = os.environ.get("IAM_JWT_ISSUER", "http://localhost:8000")
IAM_JWT_ACTIVE_KID = os.environ.get("IAM_JWT_ACTIVE_KID", "local")
IAM_JWT_PRIVATE_KEY_FILE = os.environ.get("IAM_JWT_PRIVATE_KEY_FILE")
IAM_JWT_PUBLIC_KEYS_DIR = os.environ.get("IAM_JWT_PUBLIC_KEYS_DIR")
IAM_OAUTH_ENCRYPTION_KEY = read_secret("IAM_OAUTH_ENCRYPTION_KEY", default=None)
IAM_GOOGLE_CLIENT_ID = os.environ.get("IAM_GOOGLE_CLIENT_ID", "")
IAM_GOOGLE_CLIENT_SECRET = read_secret("IAM_GOOGLE_CLIENT_SECRET", default="")
IAM_GOOGLE_CALLBACK_URL = os.environ.get("IAM_GOOGLE_CALLBACK_URL", "")
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = read_secret("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", default=True)
EMAIL_USE_SSL = env_bool("EMAIL_USE_SSL", default=False)
EMAIL_TIMEOUT = int(os.environ.get("EMAIL_TIMEOUT", "8"))
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "")
IAM_LOGIN_RATE_LIMITS = {
    "ip": (30, 60),
    "platform": (600, 60),
    "account": (10, 900),
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_SCHEMA_CLASS": "rest_framework.schemas.openapi.AutoSchema",
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.platforms.authentication.PlatformCredentialAuthentication"
    ],
    "DEFAULT_PAGINATION_CLASS": "apps.common.pagination.DefaultCursorPagination",
    "UNAUTHENTICATED_USER": None,
}

SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"request_id": {"()": "apps.common.logging.RequestIdFilter"}},
    "formatters": {"json": {"()": "apps.common.logging.JsonFormatter"}},
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json",
            "filters": ["request_id"],
        },
    },
    "root": {"handlers": ["console"], "level": os.environ.get("LOG_LEVEL", "INFO")},
    "loggers": {
        "django.server": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}
