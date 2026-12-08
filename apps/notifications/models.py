import uuid

from django.db import models
from django.db.models import Q


class EmailTemplate(models.Model):
    class Purpose(models.TextChoices):
        INVITE = "invite", "Invitation"
        VERIFY_EMAIL = "verify_email", "Verify email"
        PASSWORD_RESET = "password_reset", "Password reset"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    platform = models.ForeignKey("platforms.Platform", on_delete=models.PROTECT)
    purpose = models.CharField(max_length=24, choices=Purpose.choices)
    version = models.PositiveIntegerField()
    subject = models.CharField(max_length=200)
    html = models.TextField()
    text = models.TextField(blank=True)
    status = models.CharField(max_length=16, default="draft")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "iam_email_templates"
        constraints = [
            models.UniqueConstraint(
                fields=["platform", "purpose", "version"], name="uq_iam_email_template_version"
            ),
            models.UniqueConstraint(
                fields=["platform", "purpose"],
                condition=Q(status="active"),
                name="uq_iam_active_email_template",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["draft", "active", "archived"]),
                name="ck_iam_email_template_status",
            ),
        ]


class EmailAction(models.Model):
    class Purpose(models.TextChoices):
        VERIFY_EMAIL = "verify_email", "Verify email"
        PASSWORD_RESET = "password_reset", "Password reset"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    platform = models.ForeignKey("platforms.Platform", on_delete=models.PROTECT)
    user = models.ForeignKey("accounts.PlatformUser", on_delete=models.PROTECT)
    purpose = models.CharField(max_length=24, choices=Purpose.choices)
    token_hash = models.CharField(max_length=64, unique=True)
    return_url = models.URLField(max_length=2048)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "iam_email_actions"
        indexes = [
            models.Index(fields=["platform", "user", "purpose"], name="ix_iam_email_action_user")
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(purpose__in=["verify_email", "password_reset"]),
                name="ck_iam_email_action_purpose",
            )
        ]


class Invitation(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        REVOKED = "revoked", "Revoked"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    platform = models.ForeignKey("platforms.Platform", on_delete=models.PROTECT)
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT)
    email = models.EmailField(max_length=254)
    normalized_email = models.CharField(max_length=254)
    role_ids = models.JSONField(default=list, blank=True)
    token_hash = models.CharField(max_length=64, unique=True)
    return_url = models.URLField(max_length=2048)
    expires_at = models.DateTimeField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    invited_by = models.CharField(max_length=64, blank=True)
    accepted_by = models.ForeignKey(
        "accounts.PlatformUser", null=True, blank=True, on_delete=models.PROTECT
    )
    accepted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "iam_invitations"
        indexes = [
            models.Index(
                fields=["tenant", "normalized_email", "status"], name="ix_iam_invite_scope"
            )
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=["pending", "accepted", "revoked"]),
                name="ck_iam_invitation_status",
            ),
        ]


class EmailDelivery(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    platform = models.ForeignKey("platforms.Platform", on_delete=models.PROTECT)
    purpose = models.CharField(max_length=24)
    recipient_hash = models.CharField(max_length=64)
    result = models.CharField(max_length=16)
    reason_code = models.CharField(max_length=48, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "iam_email_deliveries"
        indexes = [models.Index(fields=["platform", "created_at"], name="ix_iam_email_delivery")]
