from django.db import transaction
from rest_framework.exceptions import ValidationError

from apps.accounts.models import PlatformUser
from apps.platforms.models import Platform
from apps.roles.models import PlatformRoleAssignment, Role, TenantRoleAssignment
from apps.tenants.models import Membership


def authorities_for_session(session):
    global_assignments = PlatformRoleAssignment.objects.filter(
        platform_id=session.platform_id,
        user_id=session.user_id,
        role__status="active",
        role__tenant__isnull=True,
    ).select_related("role")
    global_roles = [assignment.role for assignment in global_assignments]
    tenant_roles = []
    if session.tenant_id:
        tenant_roles = [
            assignment.role
            for assignment in TenantRoleAssignment.objects.filter(
                membership__platform_id=session.platform_id,
                membership__user_id=session.user_id,
                membership__tenant_id=session.tenant_id,
                membership__status=Membership.Status.ACTIVE,
                role__tenant_id=session.tenant_id,
                role__status="active",
            ).select_related("role")
        ]
    roles = global_roles + tenant_roles
    return {
        "global_roles": [role.code for role in global_roles],
        "tenant_roles": [role.code for role in tenant_roles],
        "permissions": sorted({permission for role in roles for permission in role.permissions}),
    }


@transaction.atomic
def replace_global_roles(*, platform, user_id, role_ids, request_id=""):
    platform = Platform.objects.select_for_update().get(pk=platform.pk)
    user = PlatformUser.objects.select_for_update().get(pk=user_id, platform=platform)
    roles = list(
        Role.objects.select_for_update().filter(
            pk__in=role_ids, platform=platform, tenant__isnull=True, status="active"
        )
    )
    if len(roles) != len(set(role_ids)):
        raise ValidationError({"role_ids": "One or more roles are unavailable."})
    if not platform.settings.get("allow_multiple_global_roles", False) and len(roles) > 1:
        raise ValidationError({"role_ids": "This platform permits one global role per user."})
    PlatformRoleAssignment.objects.filter(platform=platform, user=user).delete()
    PlatformRoleAssignment.objects.bulk_create(
        [PlatformRoleAssignment(platform=platform, user=user, role=role) for role in roles]
    )
    return roles


@transaction.atomic
def replace_tenant_roles(*, platform, tenant_id, membership_id, role_ids, request_id=""):
    membership = (
        Membership.objects.select_for_update()
        .select_related("tenant")
        .get(pk=membership_id, tenant_id=tenant_id, platform=platform)
    )
    roles = list(
        Role.objects.select_for_update().filter(
            pk__in=role_ids,
            platform=platform,
            tenant_id=tenant_id,
            status="active",
        )
    )
    if len(roles) != len(set(role_ids)):
        raise ValidationError({"role_ids": "One or more roles are unavailable."})
    if not platform.settings.get("allow_multiple_tenant_roles", False) and len(roles) > 1:
        raise ValidationError({"role_ids": "This platform permits one tenant role per membership."})
    TenantRoleAssignment.objects.filter(membership=membership).delete()
    TenantRoleAssignment.objects.bulk_create(
        [TenantRoleAssignment(membership=membership, role=role) for role in roles]
    )
    return roles
