import hashlib
import hmac
import math
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.throttling import BaseThrottle

from apps.authentication.models import LoginRateLimitBucket
from apps.common.email import normalize_email


@transaction.atomic
def _consume(scope, value, limit, window_seconds):
    now = timezone.now()
    key_hash = hmac.new(
        str(settings.SECRET_KEY).encode("utf-8"),
        f"{scope}:{value}".encode(),
        hashlib.sha256,
    ).hexdigest()
    bucket = (
        LoginRateLimitBucket.objects.select_for_update()
        .filter(key_hash=key_hash, scope=scope)
        .first()
    )
    if bucket is None:
        try:
            with transaction.atomic():
                bucket = LoginRateLimitBucket.objects.create(
                    key_hash=key_hash,
                    scope=scope,
                    window_started_at=now,
                    attempts=0,
                    expires_at=now + timedelta(seconds=window_seconds),
                )
        except IntegrityError:
            bucket = LoginRateLimitBucket.objects.select_for_update().get(
                key_hash=key_hash, scope=scope
            )

    if bucket.window_started_at + timedelta(seconds=window_seconds) <= now:
        bucket.window_started_at = now
        bucket.attempts = 0
    if bucket.attempts >= limit:
        retry_after = max(
            1,
            math.ceil(
                (bucket.window_started_at + timedelta(seconds=window_seconds) - now).total_seconds()
            ),
        )
        return False, retry_after

    bucket.attempts += 1
    bucket.expires_at = bucket.window_started_at + timedelta(seconds=window_seconds)
    bucket.save(update_fields=["window_started_at", "attempts", "expires_at"])
    expired_ids = list(
        LoginRateLimitBucket.objects.filter(expires_at__lt=now)
        .order_by("expires_at")
        .values_list("pk", flat=True)[:100]
    )
    if expired_ids:
        LoginRateLimitBucket.objects.filter(pk__in=expired_ids).delete()
    return True, None


class PasswordLoginThrottle(BaseThrottle):
    def allow_request(self, request, view):
        data = getattr(request, "data", {})
        if not isinstance(data, dict):
            data = {}
        platform_slug = str(data.get("platform_slug", "")).strip().lower() or "unknown"
        email = str(data.get("email", "")).strip()
        normalized_email = normalize_email(email) if email else "unknown"
        ip = request.META.get("REMOTE_ADDR", "unknown") or "unknown"
        limits = settings.IAM_LOGIN_RATE_LIMITS
        allowed, retry = _consume("ip", ip, *limits["ip"])
        if allowed:
            allowed, retry = _consume("platform", platform_slug, *limits["platform"])
        if allowed:
            allowed, retry = _consume(
                "account", f"{platform_slug}:{normalized_email}", *limits["account"]
            )
        self.wait_seconds = retry
        return allowed

    def wait(self):
        return self.wait_seconds


class GoogleOAuthThrottle(BaseThrottle):
    def allow_request(self, request, view):
        data = getattr(request, "data", {})
        if not isinstance(data, dict):
            data = {}
        platform_slug = str(data.get("platform_slug", "unknown")).strip().lower()
        ip = request.META.get("REMOTE_ADDR", "unknown") or "unknown"
        allowed, retry = _consume("ip", ip, 30, 60)
        if allowed:
            allowed, retry = _consume("platform", f"oauth:{platform_slug}", 120, 60)
        self.wait_seconds = retry
        return allowed

    def wait(self):
        return self.wait_seconds


class EmailActionThrottle(BaseThrottle):
    def allow_request(self, request, view):
        data = getattr(request, "data", {})
        if not isinstance(data, dict):
            data = {}
        ip = request.META.get("REMOTE_ADDR", "unknown") or "unknown"
        platform = str(data.get("platform_slug", "unknown")).strip().lower()
        email = normalize_email(str(data.get("email", "unknown")))
        action = view.__class__.__name__
        allowed, retry = _consume(f"email_{action}", ip, 30, 60)
        if allowed:
            allowed, retry = _consume(f"email_{action}", f"{platform}:{email}", 5, 3600)
        self.wait_seconds = retry
        return allowed

    def wait(self):
        return self.wait_seconds
