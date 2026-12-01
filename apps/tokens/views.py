from django.contrib.auth import authenticate
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from rest_framework import status
from rest_framework.exceptions import AuthenticationFailed, NotFound, PermissionDenied
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.models import AuditEvent
from apps.authentication.throttles import PasswordLoginThrottle
from apps.platforms.models import Platform
from apps.roles.models import TenantRoleAssignment
from apps.tenants.models import Membership, Tenant
from apps.tenants.services import create_tenant_with_role_templates
from apps.tokens.authentication import IAMAccessTokenAuthentication
from apps.tokens.keys import public_jwks
from apps.tokens.serializers import (
    PasswordLoginSerializer,
    RefreshTokenSerializer,
    SelfServiceTenantSerializer,
    TenantContextSerializer,
)
from apps.tokens.services import (
    InvalidRefreshToken,
    InvalidTenantContext,
    create_session,
    revoke_session,
    rotate_refresh_token,
)


def _request_id(request):
    return getattr(request, "request_id", "")


def _audit_login_failure(*, request, platform=None, user=None):
    AuditEvent.objects.create(
        platform=platform,
        actor_type="user" if user else "system",
        actor_id=str(user.pk) if user else "",
        action="auth.password_login",
        object_type="platform_user",
        object_id=str(user.pk) if user else "unknown",
        result="failure",
        request_id=_request_id(request),
    )


class PasswordSessionView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [PasswordLoginThrottle]

    def post(self, request):
        serializer = PasswordLoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        platform = Platform.objects.filter(slug=data["platform_slug"]).first()
        user = authenticate(
            request,
            email=data["email"],
            password=data["password"],
            platform_slug=data["platform_slug"],
        )
        if not user or user.email_verified_at is None:
            _audit_login_failure(request=request, platform=platform, user=user)
            raise AuthenticationFailed(
                "The supplied credentials are invalid.", code="invalid_credentials"
            )

        tenant = None
        if data.get("tenant_id") is not None:
            try:
                tenant = Tenant.objects.get(
                    pk=data["tenant_id"],
                    platform_id=platform.pk,
                    status=Tenant.Status.ACTIVE,
                    memberships__user_id=user.pk,
                    memberships__status=Membership.Status.ACTIVE,
                )
            except Tenant.DoesNotExist as exc:
                raise NotFound("The requested tenant is unavailable.") from exc

        return Response(
            create_session(user=user, tenant=tenant, request_id=_request_id(request)),
            status=status.HTTP_200_OK,
        )


class RefreshSessionView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = RefreshTokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            credentials = rotate_refresh_token(
                raw_token=serializer.validated_data["refresh_token"],
                request_id=_request_id(request),
            )
        except InvalidRefreshToken as exc:
            raise AuthenticationFailed("Invalid refresh token.") from exc
        return Response(credentials)


class RevokeCurrentSessionView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def delete(self, request):
        serializer = RefreshTokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            revoke_session(
                raw_token=serializer.validated_data["refresh_token"],
                request_id=_request_id(request),
            )
        except InvalidRefreshToken as exc:
            raise AuthenticationFailed("Invalid refresh token.") from exc
        return Response(status=status.HTTP_204_NO_CONTENT)


class CurrentUserTenantsView(APIView):
    authentication_classes = [IAMAccessTokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        memberships = (
            Membership.objects.select_related("tenant")
            .filter(
                user=request.user,
                platform_id=request.user.platform_id,
                status=Membership.Status.ACTIVE,
                tenant__status=Tenant.Status.ACTIVE,
            )
            .order_by("tenant__slug")
        )
        return Response(
            {
                "items": [
                    {
                        "tenant": {
                            "id": str(item.tenant_id),
                            "slug": item.tenant.slug,
                            "name": item.tenant.name,
                            "status": item.tenant.status,
                        },
                        "status": item.status,
                        "role_codes": list(
                            TenantRoleAssignment.objects.filter(
                                membership__user=request.user,
                                membership__tenant=item.tenant,
                                role__status="active",
                            ).values_list("role__code", flat=True)
                        ),
                    }
                    for item in memberships
                ]
            }
        )


class CurrentUserProfileView(APIView):
    authentication_classes = [IAMAccessTokenAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        claims = request.auth
        return Response(
            {
                "user_id": str(request.user.pk),
                "platform_id": str(request.user.platform_id),
                "platform_slug": request.user.platform.slug,
                "email": request.user.email,
                "display_name": request.user.display_name,
                "tenant_id": claims.get("tenant_id"),
                "global_roles": claims.get("global_roles", []),
                "tenant_roles": claims.get("tenant_roles", []),
                "permissions": claims.get("permissions", []),
            }
        )


class CurrentTenantContextView(APIView):
    authentication_classes = [IAMAccessTokenAuthentication]
    permission_classes = [IsAuthenticated]

    def put(self, request):
        serializer = TenantContextSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tenant_id = serializer.validated_data["tenant_id"]
        if (
            tenant_id is not None
            and not Membership.objects.filter(
                platform_id=request.user.platform_id,
                user=request.user,
                tenant_id=tenant_id,
                tenant__status=Tenant.Status.ACTIVE,
                status=Membership.Status.ACTIVE,
            ).exists()
        ):
            raise NotFound("The requested tenant is unavailable.")
        try:
            credentials = rotate_refresh_token(
                raw_token=serializer.validated_data["refresh_token"],
                request_id=_request_id(request),
                expected_session_id=request.auth["sid"],
                tenant_id=tenant_id,
            )
        except InvalidTenantContext as exc:
            raise NotFound("The requested tenant is unavailable.") from exc
        except InvalidRefreshToken as exc:
            raise AuthenticationFailed("Invalid session.") from exc
        return Response(credentials)


class SelfServiceTenantCreateView(APIView):
    authentication_classes = [IAMAccessTokenAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = SelfServiceTenantSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        platform = request.user.platform
        settings_data = platform.settings
        if not settings_data.get("allow_self_service_tenant_creation", False):
            raise PermissionDenied("Tenant self-service is disabled for this platform.")
        template_id = settings_data.get("self_service_owner_template_id")
        if not template_id:
            raise PermissionDenied("Tenant self-service owner role is not configured.")

        from apps.roles.models import TenantRoleTemplate

        owner_template = TenantRoleTemplate.objects.filter(
            pk=template_id, platform=platform
        ).first()
        if owner_template is None:
            raise PermissionDenied("Tenant self-service owner role is not configured.")

        try:
            with transaction.atomic():
                tenant, roles = create_tenant_with_role_templates(
                    platform=platform,
                    slug=serializer.validated_data["slug"],
                    name=serializer.validated_data["name"],
                )
                membership = Membership.objects.create(
                    platform=platform, tenant=tenant, user=request.user
                )
                owner_role = roles.get(owner_template.code)
                if owner_role is None:
                    raise PermissionDenied("Tenant self-service owner role is unavailable.")
                TenantRoleAssignment.objects.create(membership=membership, role=owner_role)
                credentials = rotate_refresh_token(
                    raw_token=serializer.validated_data["refresh_token"],
                    request_id=_request_id(request),
                    expected_session_id=request.auth["sid"],
                    tenant_id=tenant.pk,
                )
                AuditEvent.objects.create(
                    platform=platform,
                    tenant=tenant,
                    actor_type="user",
                    actor_id=str(request.user.pk),
                    action="tenant.self_service_created",
                    object_type="tenant",
                    object_id=str(tenant.pk),
                    request_id=_request_id(request),
                )
        except InvalidRefreshToken as exc:
            raise AuthenticationFailed("Invalid session.") from exc
        except IntegrityError as exc:
            raise NotFound("A tenant with this slug is unavailable.") from exc
        return Response(
            {
                "tenant": {"id": str(tenant.pk), "slug": tenant.slug, "name": tenant.name},
                "membership_id": str(membership.pk),
                "session": credentials,
            },
            status=status.HTTP_201_CREATED,
        )


def jwks_view(request):
    response = JsonResponse(public_jwks())
    response["Cache-Control"] = "public, max-age=300"
    return response
