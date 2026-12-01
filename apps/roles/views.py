from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import PlatformUser
from apps.audit.models import AuditEvent
from apps.platforms.authentication import PlatformScopePermission
from apps.roles.authentication import PlatformOrUserAuthentication
from apps.roles.models import PlatformRoleAssignment, Role, TenantRoleAssignment, TenantRoleTemplate
from apps.roles.serializers import (
    RoleAssignmentSerializer,
    RoleSerializer,
    TenantRoleTemplateSerializer,
)
from apps.roles.services import replace_global_roles, replace_tenant_roles
from apps.tenants.models import Membership, Tenant


class RoleCollectionView(APIView):
    permission_classes = [IsAuthenticated, PlatformScopePermission]
    scope_by_method = {"GET": "platform:roles:read", "POST": "platform:roles:write"}

    @property
    def platform(self):
        return self.request.auth.platform

    def get(self, request):
        roles = Role.objects.filter(platform=self.platform).order_by("tenant_id", "code")
        return Response(RoleSerializer(roles, many=True, context={"platform": self.platform}).data)

    def post(self, request):
        serializer = RoleSerializer(data=request.data, context={"platform": self.platform})
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                role = serializer.save()
                AuditEvent.objects.create(
                    platform=self.platform,
                    tenant=role.tenant,
                    actor_type="platform",
                    actor_id=self.request.auth.credential_id,
                    action="role.created",
                    object_type="role",
                    object_id=str(role.pk),
                    request_id=request.request_id,
                )
        except IntegrityError as exc:
            raise ValidationError(
                {"code": "A role with this code already exists in the scope."}
            ) from exc
        return Response(
            RoleSerializer(role, context={"platform": self.platform}).data,
            status=status.HTTP_201_CREATED,
        )


class RoleDetailView(APIView):
    permission_classes = [IsAuthenticated, PlatformScopePermission]
    scope_by_method = {
        "GET": "platform:roles:read",
        "PATCH": "platform:roles:write",
        "DELETE": "platform:roles:write",
    }

    def get_role(self, request, role_id):
        return get_object_or_404(Role, pk=role_id, platform=request.auth.platform)

    def get(self, request, role_id):
        return Response(
            RoleSerializer(
                self.get_role(request, role_id), context={"platform": request.auth.platform}
            ).data
        )

    def patch(self, request, role_id):
        role = self.get_role(request, role_id)
        serializer = RoleSerializer(
            role, data=request.data, partial=True, context={"platform": request.auth.platform}
        )
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            role = serializer.save()
            AuditEvent.objects.create(
                platform=role.platform,
                tenant=role.tenant,
                actor_type="platform",
                actor_id=request.auth.credential_id,
                action="role.updated",
                object_type="role",
                object_id=str(role.pk),
                details={"updated_fields": sorted(serializer.validated_data)},
                request_id=request.request_id,
            )
        return Response(RoleSerializer(role, context={"platform": request.auth.platform}).data)

    def delete(self, request, role_id):
        role = self.get_role(request, role_id)
        with transaction.atomic():
            role.status = "inactive"
            role.save(update_fields=["status", "updated_at"])
            AuditEvent.objects.create(
                platform=role.platform,
                tenant=role.tenant,
                actor_type="platform",
                actor_id=request.auth.credential_id,
                action="role.deactivated",
                object_type="role",
                object_id=str(role.pk),
                request_id=request.request_id,
            )
        return Response(status=status.HTTP_204_NO_CONTENT)


class TenantRoleTemplateCollectionView(APIView):
    permission_classes = [IsAuthenticated, PlatformScopePermission]
    scope_by_method = {"GET": "platform:roles:read", "POST": "platform:roles:write"}

    def get(self, request):
        items = TenantRoleTemplate.objects.filter(platform=request.auth.platform).order_by("code")
        return Response(TenantRoleTemplateSerializer(items, many=True).data)

    def post(self, request):
        serializer = TenantRoleTemplateSerializer(
            data=request.data, context={"platform": request.auth.platform}
        )
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            item = serializer.save()
            AuditEvent.objects.create(
                platform=request.auth.platform,
                actor_type="platform",
                actor_id=request.auth.credential_id,
                action="tenant_role_template.created",
                object_type="tenant_role_template",
                object_id=str(item.pk),
                request_id=request.request_id,
            )
        return Response(TenantRoleTemplateSerializer(item).data, status=status.HTTP_201_CREATED)


class PlatformUserRoleAssignmentView(APIView):
    permission_classes = [IsAuthenticated, PlatformScopePermission]
    scope_by_method = {"GET": "platform:roles:read", "PUT": "platform:roles:write"}

    def get(self, request, user_id):
        user = get_object_or_404(
            PlatformUser,
            pk=user_id,
            platform=request.auth.platform,
        )
        roles = Role.objects.filter(
            platform=request.auth.platform,
            tenant__isnull=True,
            platform_assignments__user=user,
        ).order_by("code")
        return Response(_role_assignment_payload(roles))

    def put(self, request, user_id):
        serializer = RoleAssignmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            previous_role_ids = list(
                PlatformRoleAssignment.objects.filter(
                    platform=request.auth.platform, user_id=user_id
                ).values_list("role_id", flat=True)
            )
            roles = replace_global_roles(
                platform=request.auth.platform,
                user_id=user_id,
                role_ids=serializer.validated_data["role_ids"],
                request_id=request.request_id,
            )
            AuditEvent.objects.create(
                platform=request.auth.platform,
                actor_type="platform",
                actor_id=request.auth.credential_id,
                action="platform_roles.replaced",
                object_type="platform_user",
                object_id=str(user_id),
                details={
                    "previous_role_ids": [str(role_id) for role_id in previous_role_ids],
                    "role_ids": [str(role.pk) for role in roles],
                },
                request_id=request.request_id,
            )
        return Response(
            {
                "role_ids": [str(role.pk) for role in roles],
                "role_codes": [role.code for role in roles],
            }
        )


class TenantMembershipRoleAssignmentView(APIView):
    authentication_classes = [PlatformOrUserAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request, tenant_id, membership_id):
        credential = request.auth if hasattr(request.auth, "scopes") else None
        if credential:
            if "platform:roles:read" not in credential.scopes:
                raise PermissionDenied("Required platform scope is missing.")
            platform = credential.platform
            tenant = get_object_or_404(
                Tenant, pk=tenant_id, platform=platform, status=Tenant.Status.ACTIVE
            )
            membership = get_object_or_404(
                Membership, pk=membership_id, tenant=tenant, platform=platform
            )
        else:
            claims = request.auth
            if claims.get("tenant_id") != str(tenant_id):
                raise NotFound("Tenant is unavailable.")
            platform = request.user.platform
            tenant = get_object_or_404(
                Tenant, pk=tenant_id, platform=platform, status=Tenant.Status.ACTIVE
            )
            membership = get_object_or_404(
                Membership,
                pk=membership_id,
                tenant=tenant,
                platform=platform,
                user=request.user,
                status=Membership.Status.ACTIVE,
            )
        roles = Role.objects.filter(
            tenant=tenant,
            tenant_assignments__membership=membership,
        ).order_by("code")
        return Response(_role_assignment_payload(roles))

    @transaction.atomic
    def put(self, request, tenant_id, membership_id):
        serializer = RoleAssignmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        credential = request.auth if hasattr(request.auth, "scopes") else None
        if credential:
            if "platform:roles:write" not in credential.scopes:
                raise PermissionDenied("Required platform scope is missing.")
            platform = credential.platform
            tenant = get_object_or_404(
                Tenant.objects.select_for_update(),
                pk=tenant_id,
                platform=platform,
                status=Tenant.Status.ACTIVE,
            )
        else:
            claims = request.auth
            if claims.get("tenant_id") != str(tenant_id):
                raise NotFound("Tenant is unavailable.")
            if "iam.memberships.roles.assign" not in claims.get("permissions", []):
                raise PermissionDenied("Tenant role assignment is not permitted.")
            platform = request.user.platform
            tenant = get_object_or_404(
                Tenant.objects.select_for_update(),
                pk=tenant_id,
                platform=platform,
                status=Tenant.Status.ACTIVE,
            )

        membership = get_object_or_404(
            Membership.objects.select_for_update().select_related("user"),
            pk=membership_id,
            tenant=tenant,
            platform=platform,
            status=Membership.Status.ACTIVE,
        )
        role_ids = serializer.validated_data["role_ids"]
        if not credential:
            actor_membership = get_object_or_404(
                Membership.objects.select_for_update(),
                platform=platform,
                tenant=tenant,
                user=request.user,
                status=Membership.Status.ACTIVE,
            )
            current_codes = set(
                TenantRoleAssignment.objects.filter(
                    membership=actor_membership,
                    role__status="active",
                ).values_list("role__code", flat=True)
            )
            targets = list(Role.objects.filter(pk__in=role_ids, tenant=tenant, status="active"))
            if len(targets) != len(set(role_ids)) or any(
                not current_codes.intersection(role.assignable_by_role_codes) for role in targets
            ):
                raise PermissionDenied("One or more roles cannot be assigned by this actor.")

        with transaction.atomic():
            previous_role_ids = list(
                TenantRoleAssignment.objects.filter(membership=membership).values_list(
                    "role_id", flat=True
                )
            )
            roles = replace_tenant_roles(
                platform=platform,
                tenant_id=tenant.pk,
                membership_id=membership.pk,
                role_ids=role_ids,
                request_id=request.request_id,
            )
            AuditEvent.objects.create(
                platform=platform,
                tenant=tenant,
                actor_type="platform" if credential else "user",
                actor_id=credential.credential_id if credential else str(request.user.pk),
                action="tenant_roles.replaced",
                object_type="membership",
                object_id=str(membership.pk),
                details={
                    "previous_role_ids": [str(role_id) for role_id in previous_role_ids],
                    "role_ids": [str(role.pk) for role in roles],
                },
                request_id=request.request_id,
            )
        return Response(
            {
                "role_ids": [str(role.pk) for role in roles],
                "role_codes": [role.code for role in roles],
            }
        )


def _role_assignment_payload(roles):
    return {
        "role_ids": [str(role.pk) for role in roles],
        "role_codes": [role.code for role in roles],
    }
