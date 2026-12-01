import uuid

import jwt
from django.utils import timezone
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed

from apps.accounts.models import PlatformUser
from apps.platforms.models import Platform
from apps.tenants.models import Membership, Tenant
from apps.tokens.keys import decode_access_token
from apps.tokens.models import AuthSession


class IAMAccessTokenAuthentication(BaseAuthentication):
    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if not parts:
            return None
        if parts[0].lower() != b"bearer" or len(parts) != 2:
            raise AuthenticationFailed("Invalid access token.")
        try:
            token = parts[1].decode("ascii")
            claims = decode_access_token(token)
            user_id = uuid.UUID(claims["sub"])
            platform_id = uuid.UUID(claims["platform_id"])
            session_id = uuid.UUID(claims["sid"])
            if claims["aud"] != f"urn:iam:platform:{platform_id}":
                raise ValueError("Invalid audience.")
            user = PlatformUser.objects.select_related("platform").get(
                pk=user_id,
                platform_id=platform_id,
                is_active=True,
                is_suspended=False,
                email_verified_at__isnull=False,
                platform__status=Platform.Status.ACTIVE,
            )
            if not AuthSession.objects.filter(
                pk=session_id,
                platform_id=platform_id,
                user_id=user_id,
                revoked_at__isnull=True,
                expires_at__gt=timezone.now(),
            ).exists():
                raise ValueError("Session is inactive.")
            tenant_id = claims.get("tenant_id")
            if tenant_id:
                tenant_id = uuid.UUID(tenant_id)
                if not Membership.objects.filter(
                    platform_id=platform_id,
                    user_id=user_id,
                    tenant_id=tenant_id,
                    tenant__status=Tenant.Status.ACTIVE,
                    status=Membership.Status.ACTIVE,
                ).exists():
                    raise ValueError("Tenant context is no longer active.")
        except (
            jwt.PyJWTError,
            UnicodeDecodeError,
            KeyError,
            TypeError,
            ValueError,
            PlatformUser.DoesNotExist,
        ) as exc:
            raise AuthenticationFailed("Invalid access token.") from exc
        return user, claims
