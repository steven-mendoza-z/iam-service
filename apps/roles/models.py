import uuid

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class Role(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    platform = models.ForeignKey(
        "platforms.Platform", on_delete=models.PROTECT, related_name="roles"
    )
    tenant = models.ForeignKey(
        "tenants.Tenant", null=True, blank=True, on_delete=models.PROTECT, related_name="roles"
    )
    code = models.SlugField(max_length=80)
    name = models.CharField(max_length=120)
    permissions = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=16, default="active")
    assignable_by_role_codes = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "iam_roles"
        constraints = [
            models.UniqueConstraint(
                fields=["platform", "code"],
                condition=Q(tenant__isnull=True),
                name="uq_iam_global_role_code",
            ),
            models.UniqueConstraint(
                fields=["tenant", "code"],
                condition=Q(tenant__isnull=False),
                name="uq_iam_tenant_role_code",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["active", "inactive"]), name="ck_iam_role_status"
            ),
        ]

    def clean(self):
        super().clean()
        if self.tenant_id and self.platform_id and self.tenant.platform_id != self.platform_id:
            raise ValidationError({"tenant": "Tenant must belong to the role platform."})
        if not isinstance(self.permissions, list) or any(
            not isinstance(permission, str) or not permission.strip()
            for permission in self.permissions
        ):
            raise ValidationError({"permissions": "Permissions must be non-empty strings."})
        if not isinstance(self.assignable_by_role_codes, list) or any(
            not isinstance(code, str) for code in self.assignable_by_role_codes
        ):
            raise ValidationError({"assignable_by_role_codes": "Role codes must be strings."})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class TenantRoleTemplate(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    platform = models.ForeignKey(
        "platforms.Platform", on_delete=models.PROTECT, related_name="tenant_role_templates"
    )
    code = models.SlugField(max_length=80)
    name = models.CharField(max_length=120)
    permissions = models.JSONField(default=list, blank=True)
    assignable_by_role_codes = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "iam_tenant_role_templates"
        constraints = [
            models.UniqueConstraint(fields=["platform", "code"], name="uq_iam_role_template_code")
        ]


class PlatformRoleAssignment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    platform = models.ForeignKey("platforms.Platform", on_delete=models.PROTECT)
    user = models.ForeignKey(
        "accounts.PlatformUser", on_delete=models.PROTECT, related_name="global_role_assignments"
    )
    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name="platform_assignments")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "iam_platform_role_assignments"
        constraints = [
            models.UniqueConstraint(fields=["user", "role"], name="uq_iam_platform_role_assignment")
        ]

    def clean(self):
        super().clean()
        if self.user_id and self.platform_id and self.user.platform_id != self.platform_id:
            raise ValidationError({"user": "User must belong to the assignment platform."})
        if self.role_id and (self.role.platform_id != self.platform_id or self.role.tenant_id):
            raise ValidationError(
                {"role": "Role must be global and belong to the assignment platform."}
            )

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)


class TenantRoleAssignment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    membership = models.ForeignKey(
        "tenants.Membership", on_delete=models.PROTECT, related_name="role_assignments"
    )
    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name="tenant_assignments")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "iam_tenant_role_assignments"
        constraints = [
            models.UniqueConstraint(
                fields=["membership", "role"], name="uq_iam_tenant_role_assignment"
            )
        ]

    def clean(self):
        super().clean()
        if self.membership_id and self.role_id:
            if self.membership.tenant_id != self.role.tenant_id:
                raise ValidationError({"role": "Role must belong to the membership tenant."})
            if self.membership.platform_id != self.role.platform_id:
                raise ValidationError({"role": "Role must belong to the membership platform."})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)
