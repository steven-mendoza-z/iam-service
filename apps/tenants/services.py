from django.db import transaction

from apps.roles.models import Role, TenantRoleTemplate
from apps.tenants.models import Tenant


@transaction.atomic
def create_tenant_with_role_templates(*, platform, slug, name):
    tenant = Tenant.objects.create(platform=platform, slug=slug, name=name)
    templates = list(TenantRoleTemplate.objects.filter(platform=platform).order_by("code"))
    roles = [
        Role(
            platform=platform,
            tenant=tenant,
            code=template.code,
            name=template.name,
            permissions=template.permissions,
            assignable_by_role_codes=template.assignable_by_role_codes,
        )
        for template in templates
    ]
    Role.objects.bulk_create(roles)
    return tenant, {role.code: role for role in roles}
