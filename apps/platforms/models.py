import uuid

from django.contrib.auth.hashers import check_password, make_password
from django.db import models
from django.utils import timezone


class Platform(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    slug = models.SlugField(max_length=80, unique=True)
    name = models.CharField(max_length=200)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    settings = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "iam_platforms"
        ordering = ["slug"]

    def __str__(self) -> str:
        return self.name


class PlatformCredential(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    platform = models.ForeignKey(Platform, on_delete=models.PROTECT, related_name="credentials")
    credential_id = models.CharField(max_length=32, unique=True)
    secret_hash = models.CharField(max_length=128)
    scopes = models.JSONField(default=list)
    expires_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "iam_platform_credentials"
        ordering = ["created_at"]

    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def is_anonymous(self) -> bool:
        return False

    @classmethod
    def issue(cls, *, platform, scopes, expires_at=None):
        import secrets

        credential_id = secrets.token_urlsafe(12)
        secret = secrets.token_urlsafe(32)
        credential = cls.objects.create(
            platform=platform,
            credential_id=credential_id,
            secret_hash=make_password(secret),
            scopes=sorted(set(scopes)),
            expires_at=expires_at,
        )
        return credential, f"psk_{credential_id}.{secret}"

    def matches_secret(self, secret: str) -> bool:
        return check_password(secret, self.secret_hash)

    def can_authenticate(self, *, now=None) -> bool:
        now = now or timezone.now()
        return (
            self.platform.status == Platform.Status.ACTIVE
            and self.revoked_at is None
            and (self.expires_at is None or self.expires_at > now)
        )


class WebhookSubscription(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    platform = models.ForeignKey(Platform, on_delete=models.PROTECT, related_name="webhooks")
    url = models.URLField(max_length=2048)
    encrypted_secret = models.TextField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "iam_webhook_subscriptions"
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(fields=["platform", "url"], name="uq_iam_webhook_platform_url")
        ]
