from django.contrib.auth.base_user import BaseUserManager
from django.db import transaction

from apps.common.email import normalize_email


class PlatformUserManager(BaseUserManager):
    use_in_migrations = True

    @transaction.atomic
    def create_user(self, platform, email: str, password: str | None = None, **extra_fields):
        from apps.audit.models import AuditEvent

        if platform is None:
            raise ValueError("A platform is required for every platform user.")
        if not email or not email.strip():
            raise ValueError("An email address is required.")

        user = self.model(
            platform=platform,
            email=email.strip(),
            normalized_email=normalize_email(email),
            **extra_fields,
        )
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        AuditEvent.objects.create(
            platform=platform,
            actor_type="system",
            action="platform_user.created",
            object_type="platform_user",
            object_id=str(user.pk),
        )
        return user
