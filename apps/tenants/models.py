import uuid

from django.core.exceptions import ValidationError
from django.db import models


class Tenant(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    platform = models.ForeignKey(
        "platforms.Platform", on_delete=models.PROTECT, related_name="tenants"
    )
    slug = models.SlugField(max_length=80)
    name = models.CharField(max_length=200)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "iam_tenants"
        ordering = ["slug"]
        constraints = [
            models.UniqueConstraint(fields=["platform", "slug"], name="uq_iam_tenant_platform_slug")
        ]

    def __str__(self) -> str:
        return f"{self.platform.slug}/{self.slug}"


class Membership(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    platform = models.ForeignKey("platforms.Platform", on_delete=models.PROTECT)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="memberships")
    user = models.ForeignKey(
        "accounts.PlatformUser", on_delete=models.PROTECT, related_name="memberships"
    )
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    function = models.CharField(max_length=120, blank=True)
    joined_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "iam_memberships"
        ordering = ["joined_at"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "user"], name="uq_iam_membership_tenant_user")
        ]
        indexes = [
            models.Index(fields=["platform", "user", "status"], name="ix_iam_membership_user")
        ]

    def clean(self):
        super().clean()
        if self.tenant_id and self.platform_id and self.tenant.platform_id != self.platform_id:
            raise ValidationError({"tenant": "Tenant must belong to the membership platform."})
        if self.user_id and self.platform_id and self.user.platform_id != self.platform_id:
            raise ValidationError({"user": "User must belong to the membership platform."})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)
