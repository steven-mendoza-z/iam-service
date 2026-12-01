import uuid

from django.db import models


class AuthSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    platform = models.ForeignKey("platforms.Platform", on_delete=models.PROTECT)
    user = models.ForeignKey("accounts.PlatformUser", on_delete=models.PROTECT)
    tenant = models.ForeignKey("tenants.Tenant", null=True, blank=True, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "iam_auth_sessions"
        indexes = [
            models.Index(fields=["platform", "user", "revoked_at"], name="ix_iam_session_user"),
            models.Index(fields=["expires_at"], name="ix_iam_session_expiry"),
        ]


class RefreshToken(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(
        AuthSession, on_delete=models.PROTECT, related_name="refresh_tokens"
    )
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "iam_refresh_tokens"
        indexes = [
            models.Index(fields=["session", "consumed_at"], name="ix_iam_refresh_session"),
            models.Index(fields=["expires_at"], name="ix_iam_refresh_expiry"),
        ]
