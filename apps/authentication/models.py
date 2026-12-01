import uuid

from django.core.exceptions import ValidationError
from django.db import models


class ExternalIdentity(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    platform = models.ForeignKey(
        "platforms.Platform", on_delete=models.PROTECT, related_name="external_identities"
    )
    user = models.ForeignKey(
        "accounts.PlatformUser", on_delete=models.PROTECT, related_name="external_identities"
    )
    provider = models.CharField(max_length=32)
    provider_subject = models.CharField(max_length=255)
    email = models.EmailField(max_length=254, blank=True)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "iam_external_identities"
        constraints = [
            models.UniqueConstraint(
                fields=["platform", "provider", "provider_subject"],
                name="uq_iam_external_platform_provider_sub",
            )
        ]

    def clean(self):
        super().clean()
        if self.user_id and self.platform_id and self.user.platform_id != self.platform_id:
            raise ValidationError({"user": "User must belong to the external identity platform."})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class LoginRateLimitBucket(models.Model):
    id = models.BigAutoField(primary_key=True)
    key_hash = models.CharField(max_length=64)
    scope = models.CharField(max_length=16)
    window_started_at = models.DateTimeField()
    attempts = models.PositiveIntegerField(default=0)
    expires_at = models.DateTimeField()

    class Meta:
        db_table = "iam_login_rate_limits"
        constraints = [
            models.UniqueConstraint(fields=["key_hash", "scope"], name="uq_iam_login_limit_key")
        ]
        indexes = [models.Index(fields=["expires_at"], name="ix_iam_login_limit_expiry")]


class OAuthProviderConfig(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    platform = models.OneToOneField(
        "platforms.Platform", on_delete=models.PROTECT, related_name="google_oauth_config"
    )
    mode = models.CharField(max_length=16, default="shared")
    client_id = models.CharField(max_length=255, blank=True)
    encrypted_client_secret = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "iam_oauth_provider_configs"


class OAuthTransaction(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    platform = models.ForeignKey("platforms.Platform", on_delete=models.PROTECT)
    state_hash = models.CharField(max_length=64, unique=True)
    nonce = models.CharField(max_length=64)
    code_challenge = models.CharField(max_length=128)
    provider_code_verifier = models.CharField(max_length=128)
    return_url = models.URLField(max_length=2048)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "iam_oauth_transactions"
        indexes = [models.Index(fields=["expires_at"], name="ix_iam_oauth_tx_expiry")]


class OAuthLoginTicket(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    platform = models.ForeignKey("platforms.Platform", on_delete=models.PROTECT)
    user = models.ForeignKey("accounts.PlatformUser", on_delete=models.PROTECT)
    token_hash = models.CharField(max_length=64, unique=True)
    code_challenge = models.CharField(max_length=128)
    return_url = models.URLField(max_length=2048)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "iam_oauth_login_tickets"
        indexes = [models.Index(fields=["expires_at"], name="ix_iam_oauth_ticket_expiry")]
