import uuid

from django.contrib.auth.base_user import AbstractBaseUser
from django.db import models

from apps.accounts.managers import PlatformUserManager
from apps.common.email import normalize_email


class PlatformUser(AbstractBaseUser):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    platform = models.ForeignKey(
        "platforms.Platform",
        on_delete=models.PROTECT,
        related_name="users",
    )
    email = models.EmailField(max_length=254)
    normalized_email = models.CharField(max_length=254, editable=False)
    display_name = models.CharField(max_length=200, blank=True)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=False)
    is_suspended = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = PlatformUserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["platform"]

    class Meta:
        db_table = "iam_platform_users"
        constraints = [
            models.UniqueConstraint(
                fields=["platform", "normalized_email"],
                name="uq_iam_user_platform_email",
            ),
        ]
        indexes = [models.Index(fields=["platform", "email"], name="ix_iam_user_platform_email")]

    def save(self, *args, **kwargs):
        self.normalized_email = normalize_email(self.email)
        if kwargs.get("update_fields") is not None:
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {"normalized_email"}
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.email
