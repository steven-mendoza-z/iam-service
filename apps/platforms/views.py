import secrets

from cryptography.fernet import Fernet
from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.fields import DateTimeField
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.common.exceptions import Conflict
from apps.common.pagination import DefaultCursorPagination
from apps.platforms.authentication import PlatformScopePermission
from apps.platforms.models import Platform, PlatformCredential, WebhookSubscription
from apps.platforms.serializers import (
    MembershipSerializer,
    PlatformSettingsSerializer,
    PlatformUserSerializer,
    TenantSerializer,
)
from apps.platforms.services import record_platform_event
from apps.platforms.webhooks import validate_webhook_url
from apps.roles.authz import record_authorization_change
from apps.roles.permissions import GatewayMutationMixin, GatewaySignedMutationPermission
from apps.tenants.models import Membership, Tenant
from apps.tenants.services import create_tenant_with_role_templates


class PlatformAdminView(APIView):
    permission_classes = [IsAuthenticated, PlatformScopePermission]
    scope_by_method = {}

    @property
    def platform(self):
        return self.request.auth.platform


class TenantListCreateView(PlatformAdminView):
    scope_by_method = {"GET": "platform:tenants:read", "POST": "platform:tenants:write"}

    def get(self, request):
        queryset = Tenant.objects.filter(platform=self.platform).order_by("created_at", "id")
        paginator = DefaultCursorPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(TenantSerializer(page, many=True).data)

    def post(self, request):
        serializer = TenantSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                tenant, _ = create_tenant_with_role_templates(
                    platform=self.platform,
                    slug=serializer.validated_data["slug"],
                    name=serializer.validated_data["name"],
                )
                record_platform_event(
                    request=request,
                    action="tenant.created",
                    object_type="tenant",
                    object_id=tenant.pk,
                    tenant=tenant,
                )
        except IntegrityError as exc:
            raise Conflict({"slug": "A tenant with this slug already exists."}) from exc
        return Response(TenantSerializer(tenant).data, status=status.HTTP_201_CREATED)


class TenantDetailView(GatewayMutationMixin, PlatformAdminView):
    scope_by_method = {"GET": "platform:tenants:read", "PATCH": "platform:tenants:write"}

    def get_tenant(self, tenant_id):
        return get_object_or_404(Tenant, pk=tenant_id, platform=self.platform)

    def get_permissions(self):
        permissions = super().get_permissions()
        if self.request.method == "PATCH":
            permissions.append(GatewaySignedMutationPermission())
        return permissions

    def get(self, request, tenant_id):
        return Response(TenantSerializer(self.get_tenant(tenant_id)).data)

    def patch(self, request, tenant_id):
        tenant = self.get_tenant(tenant_id)
        serializer = TenantSerializer(tenant, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                previous_status = tenant.status
                tenant = serializer.save()
                affected_users = (
                    tenant.memberships.values_list("user_id", flat=True).distinct()
                    if tenant.status != previous_status
                    else []
                )
                invalidations = record_authorization_change(
                    platform_id=tenant.platform_id,
                    user_ids=affected_users,
                )
                record_platform_event(
                    request=request,
                    action="tenant.updated",
                    object_type="tenant",
                    object_id=tenant.pk,
                    tenant=tenant,
                    details={"status": tenant.status},
                )
        except IntegrityError as exc:
            raise Conflict({"slug": "A tenant with this slug already exists."}) from exc
        return Response({**TenantSerializer(tenant).data, "authz_invalidations": invalidations})


class PlatformUserListView(PlatformAdminView):
    scope_by_method = {"GET": "platform:users:read"}

    def get(self, request):
        queryset = self.platform.users.all()
        email = request.query_params.get("email")
        if email:
            queryset = queryset.filter(email__icontains=email.strip())
        queryset = queryset.order_by("created_at", "id")
        paginator = DefaultCursorPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(PlatformUserSerializer(page, many=True).data)


class PlatformUserDetailView(GatewayMutationMixin, PlatformAdminView):
    scope_by_method = {"GET": "platform:users:read", "PATCH": "platform:users:write"}

    def get_user(self, user_id):
        return get_object_or_404(self.platform.users, pk=user_id)

    def get_permissions(self):
        permissions = super().get_permissions()
        if self.request.method == "PATCH":
            permissions.append(GatewaySignedMutationPermission())
        return permissions

    def get(self, request, user_id):
        return Response(PlatformUserSerializer(self.get_user(user_id)).data)

    def patch(self, request, user_id):
        user = self.get_user(user_id)
        previous_is_active = user.is_active
        if "is_active" in request.data:
            user.is_suspended = not bool(request.data["is_active"])
        serializer = PlatformUserSerializer(user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            user = serializer.save()
            if "is_active" in request.data:
                user.is_suspended = not user.is_active
                user.save(update_fields=["is_suspended", "updated_at"])
            invalidations = record_authorization_change(
                platform_id=user.platform_id,
                user_ids=[user.pk] if previous_is_active != user.is_active else [],
            )
            record_platform_event(
                request=request,
                action="user.updated",
                object_type="platform_user",
                object_id=user.pk,
                details={"is_active": user.is_active},
            )
        return Response({**PlatformUserSerializer(user).data, "authz_invalidations": invalidations})


class MembershipListCreateView(PlatformAdminView):
    scope_by_method = {"GET": "platform:users:read", "POST": "platform:users:write"}

    def get_tenant(self, tenant_id):
        return get_object_or_404(Tenant, pk=tenant_id, platform=self.platform)

    def get(self, request, tenant_id):
        tenant = self.get_tenant(tenant_id)
        queryset = Membership.objects.filter(platform=self.platform, tenant=tenant).order_by(
            "joined_at", "id"
        )
        paginator = DefaultCursorPagination()
        paginator.ordering = ("joined_at", "id")
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(MembershipSerializer(page, many=True).data)

    def post(self, request, tenant_id):
        tenant = self.get_tenant(tenant_id)
        if tenant.status != Tenant.Status.ACTIVE:
            raise ValidationError({"tenant_id": "Cannot add members to a suspended tenant."})
        serializer = MembershipSerializer(data=request.data, context={"platform": self.platform})
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                membership = Membership.objects.create(
                    platform=self.platform,
                    tenant=tenant,
                    user_id=serializer.validated_data["user_id"],
                    function=serializer.validated_data.get("function", ""),
                )
                record_platform_event(
                    request=request,
                    action="membership.created",
                    object_type="membership",
                    object_id=membership.pk,
                    tenant=tenant,
                    details={"tenant_id": str(tenant.pk)},
                )
        except (IntegrityError, DjangoValidationError) as exc:
            raise Conflict({"user_id": "User is already a member of this tenant."}) from exc
        return Response(MembershipSerializer(membership).data, status=status.HTTP_201_CREATED)


class MembershipDetailView(GatewayMutationMixin, PlatformAdminView):
    scope_by_method = {"PATCH": "platform:users:write"}

    def get_permissions(self):
        permissions = super().get_permissions()
        permissions.append(GatewaySignedMutationPermission())
        return permissions

    def patch(self, request, tenant_id, membership_id):
        membership = get_object_or_404(
            Membership.objects.select_related("user", "tenant"),
            pk=membership_id,
            tenant_id=tenant_id,
            platform=self.platform,
        )
        if not request.data or not set(request.data).issubset({"status", "function"}):
            raise ValidationError("Only status and function can be updated.")
        serializer = MembershipSerializer(membership, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            previous_status = membership.status
            membership = serializer.save()
            invalidations = record_authorization_change(
                platform_id=membership.platform_id,
                user_ids=[membership.user_id] if previous_status != membership.status else [],
            )
            record_platform_event(
                request=request,
                action="membership.updated",
                object_type="membership",
                object_id=membership.pk,
                tenant=membership.tenant,
                details={"tenant_id": str(membership.tenant_id), "status": membership.status},
            )
        return Response(
            {**MembershipSerializer(membership).data, "authz_invalidations": invalidations}
        )


class PlatformSettingsView(PlatformAdminView):
    scope_by_method = {"GET": "platform:users:read", "PATCH": "platform:users:write"}

    def get(self, request):
        settings_data = request.auth.platform.settings
        return Response(
            {
                "allow_multiple_global_roles": settings_data.get(
                    "allow_multiple_global_roles", False
                ),
                "allow_multiple_tenant_roles": settings_data.get(
                    "allow_multiple_tenant_roles", False
                ),
                "allow_self_service_tenant_creation": settings_data.get(
                    "allow_self_service_tenant_creation", False
                ),
                "self_service_owner_template_id": settings_data.get(
                    "self_service_owner_template_id"
                ),
                "allowed_redirect_uris": settings_data.get("allowed_redirect_uris", []),
                "auth_action_redirect_uri": settings_data.get("auth_action_redirect_uri"),
            }
        )

    def patch(self, request):
        serializer = PlatformSettingsSerializer(
            data=request.data, context={"platform": request.auth.platform}
        )
        serializer.is_valid(raise_exception=True)
        platform = request.auth.platform
        platform.settings = {**platform.settings, **serializer.validated_data}
        platform.save(update_fields=["settings", "updated_at"])
        record_platform_event(
            request=request,
            action="platform.settings.updated",
            object_type="platform",
            object_id=platform.pk,
            details={"keys": sorted(serializer.validated_data)},
        )
        return Response(serializer.validated_data)


class PlatformCredentialCollectionView(PlatformAdminView):
    scope_by_method = {"POST": "platform:credentials:rotate"}
    allowed_scopes = {
        "platform:auth:exchange",
        "platform:users:read",
        "platform:users:write",
        "platform:tenants:read",
        "platform:tenants:write",
        "platform:roles:read",
        "platform:roles:write",
        "platform:oauth:read",
        "platform:oauth:write",
        "platform:templates:read",
        "platform:templates:write",
        "platform:credentials:rotate",
        "platform:webhooks:read",
        "platform:webhooks:write",
    }

    def post(self, request):
        scopes = request.data.get("scopes")
        expires_at = request.data.get("expires_at")
        if not isinstance(scopes, list) or not scopes:
            raise ValidationError({"scopes": "Provide one or more scopes."})
        if len(scopes) != len(set(scopes)) or not set(scopes).issubset(self.allowed_scopes):
            raise ValidationError({"scopes": "One or more scopes are invalid."})
        if not set(scopes).issubset(request.auth.scopes):
            raise ValidationError({"scopes": "A credential cannot grant scopes it does not have."})

        if expires_at is not None:
            expires_at = DateTimeField().to_internal_value(expires_at)
            if expires_at <= timezone.now():
                raise ValidationError({"expires_at": "Expiration must be in the future."})

        try:
            with transaction.atomic():
                platform = Platform.objects.select_for_update().get(pk=self.platform.pk)
                credential, secret = PlatformCredential.issue(
                    platform=platform, scopes=scopes, expires_at=expires_at
                )
                record_platform_event(
                    request=request,
                    action="platform_credential.created",
                    object_type="platform_credential",
                    object_id=credential.credential_id,
                    details={"scopes": credential.scopes},
                )
        except IntegrityError as exc:
            raise Conflict("Could not create the credential; retry the request.") from exc
        return Response(
            {
                "credential_id": credential.credential_id,
                "secret": secret,
                "scopes": credential.scopes,
                "expires_at": credential.expires_at,
            },
            status=status.HTTP_201_CREATED,
        )


class PlatformCredentialDetailView(PlatformAdminView):
    scope_by_method = {"DELETE": "platform:credentials:rotate"}

    def delete(self, request, credential_id):
        credential = get_object_or_404(
            PlatformCredential, credential_id=credential_id, platform=self.platform
        )
        now = timezone.now()
        with transaction.atomic():
            Platform.objects.select_for_update().get(pk=self.platform.pk)
            other_active = PlatformCredential.objects.filter(
                platform=self.platform, revoked_at=None
            )
            other_active = other_active.filter(
                Q(expires_at__isnull=True) | Q(expires_at__gt=now)
            ).exclude(pk=credential.pk)
            if not other_active.exists():
                raise Conflict("Create another active credential before revoking the last one.")
            if credential.revoked_at is None:
                credential.revoked_at = now
                credential.save(update_fields=["revoked_at"])
                record_platform_event(
                    request=request,
                    action="platform_credential.revoked",
                    object_type="platform_credential",
                    object_id=credential.credential_id,
                )
        return Response(status=status.HTTP_204_NO_CONTENT)


class PlatformWebhookCollectionView(PlatformAdminView):
    scope_by_method = {"GET": "platform:webhooks:read", "POST": "platform:webhooks:write"}

    def get(self, request):
        data = [
            {
                "id": str(item.id),
                "url": item.url,
                "is_active": item.is_active,
                "created_at": item.created_at,
                "updated_at": item.updated_at,
            }
            for item in self.platform.webhooks.all()
        ]
        return Response(data)

    def post(self, request):
        url = request.data.get("url")
        if not isinstance(url, str):
            raise ValidationError({"url": "A webhook URL is required."})
        try:
            validate_webhook_url(url)
        except ValueError as exc:
            raise ValidationError({"url": str(exc)}) from exc
        secret = secrets.token_urlsafe(32)
        encrypted = (
            Fernet(settings.IAM_OAUTH_ENCRYPTION_KEY.encode()).encrypt(secret.encode()).decode()
        )
        try:
            subscription = WebhookSubscription.objects.create(
                platform=self.platform, url=url, encrypted_secret=encrypted
            )
        except IntegrityError as exc:
            raise Conflict({"url": "This webhook URL already exists for the platform."}) from exc
        record_platform_event(
            request=request,
            action="platform.webhook.created",
            object_type="webhook",
            object_id=subscription.pk,
        )
        return Response(
            {
                "id": str(subscription.id),
                "url": subscription.url,
                "is_active": subscription.is_active,
                "secret": secret,
                "created_at": subscription.created_at,
            },
            status=status.HTTP_201_CREATED,
        )


class PlatformWebhookDetailView(PlatformAdminView):
    scope_by_method = {
        "PATCH": "platform:webhooks:write",
        "DELETE": "platform:webhooks:write",
        "POST": "platform:webhooks:write",
    }

    def get_webhook(self, webhook_id):
        return get_object_or_404(WebhookSubscription, pk=webhook_id, platform=self.platform)

    def patch(self, request, webhook_id):
        webhook = self.get_webhook(webhook_id)
        if not isinstance(request.data.get("is_active"), bool) or set(request.data) != {
            "is_active"
        }:
            raise ValidationError({"is_active": "Provide only a boolean is_active value."})
        webhook.is_active = request.data["is_active"]
        webhook.save(update_fields=["is_active", "updated_at"])
        record_platform_event(
            request=request,
            action="platform.webhook.updated",
            object_type="webhook",
            object_id=webhook.pk,
            details={"is_active": webhook.is_active},
        )
        return Response({"id": str(webhook.id), "url": webhook.url, "is_active": webhook.is_active})

    def post(self, request, webhook_id):
        webhook = self.get_webhook(webhook_id)
        secret = secrets.token_urlsafe(32)
        webhook.encrypted_secret = (
            Fernet(settings.IAM_OAUTH_ENCRYPTION_KEY.encode()).encrypt(secret.encode()).decode()
        )
        webhook.save(update_fields=["encrypted_secret", "updated_at"])
        record_platform_event(
            request=request,
            action="platform.webhook.secret_rotated",
            object_type="webhook",
            object_id=webhook.pk,
        )
        return Response({"id": str(webhook.id), "secret": secret})

    def delete(self, request, webhook_id):
        webhook = self.get_webhook(webhook_id)
        webhook.is_active = False
        webhook.save(update_fields=["is_active", "updated_at"])
        record_platform_event(
            request=request,
            action="platform.webhook.disabled",
            object_type="webhook",
            object_id=webhook.pk,
        )
        return Response(status=status.HTTP_204_NO_CONTENT)
