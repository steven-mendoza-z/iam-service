import urllib.parse

from cryptography.fernet import Fernet
from django.conf import settings
from django.db import transaction
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.models import AuditEvent
from apps.authentication.models import OAuthProviderConfig
from apps.authentication.oauth import (
    complete_google_transaction,
    consume_google_cancellation,
    exchange_google_ticket,
    start_google_transaction,
)
from apps.authentication.throttles import GoogleOAuthThrottle
from apps.platforms.authentication import PlatformScopePermission
from apps.platforms.models import Platform
from apps.tokens.serializers import (
    GoogleTicketExchangeSerializer,
    GoogleTransactionSerializer,
    OAuthProviderConfigSerializer,
)
from apps.tokens.services import create_session


class GoogleTransactionView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [GoogleOAuthThrottle]

    def post(self, request):
        serializer = GoogleTransactionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        platform = get_object_or_404(
            Platform, slug=serializer.validated_data["platform_slug"], status=Platform.Status.ACTIVE
        )
        result = start_google_transaction(
            platform=platform,
            return_url=serializer.validated_data["return_url"],
            code_challenge=serializer.validated_data["code_challenge"],
        )
        return Response(result)


class GoogleCallbackView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        state = request.query_params.get("state", "")
        provider_error = request.query_params.get("error")
        if provider_error:
            return_url = consume_google_cancellation(state=state)
            if return_url:
                return HttpResponseRedirect(
                    f"{return_url}{'&' if '?' in return_url else '?'}"
                    f"{urllib.parse.urlencode({'error': 'oauth_cancelled'})}"
                )
            raise AuthenticationFailed("Google login transaction is invalid or expired.")
        code = request.query_params.get("code", "")
        try:
            return_url, ticket = complete_google_transaction(
                state=state, code=code, request_id=getattr(request, "request_id", "")
            )
        except AuthenticationFailed:
            raise
        params = urllib.parse.urlencode({"ticket": ticket})
        return HttpResponseRedirect(f"{return_url}{'&' if '?' in return_url else '?'}{params}")


class GoogleTicketExchangeView(APIView):
    permission_classes = [IsAuthenticated, PlatformScopePermission]
    scope_by_method = {"POST": "platform:auth:exchange"}

    @transaction.atomic
    def post(self, request):
        serializer = GoogleTicketExchangeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user, _ = exchange_google_ticket(
            platform_credential=request.auth,
            raw_ticket=serializer.validated_data["ticket"],
            code_verifier=serializer.validated_data["code_verifier"],
            request_id=getattr(request, "request_id", ""),
        )
        return Response(
            create_session(
                user=user,
                request_id=getattr(request, "request_id", ""),
                authentication_method="google",
            )
        )


class GooglePlatformConfigView(APIView):
    permission_classes = [IsAuthenticated, PlatformScopePermission]
    scope_by_method = {"GET": "platform:oauth:read", "PUT": "platform:oauth:write"}

    def get(self, request):
        config = OAuthProviderConfig.objects.filter(platform=request.auth.platform).first()
        return Response(
            {
                "mode": config.mode if config else "shared",
                "client_id": config.client_id if config and config.mode == "platform" else "",
                "redirect_uri": settings.IAM_GOOGLE_CALLBACK_URL,
                "has_client_secret": bool(config and config.encrypted_client_secret),
            }
        )

    def put(self, request):
        serializer = OAuthProviderConfigSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        encrypted_secret = ""
        client_id = ""
        if data["mode"] == "platform":
            encrypted_secret = (
                Fernet(settings.IAM_OAUTH_ENCRYPTION_KEY.encode())
                .encrypt(data["client_secret"].encode())
                .decode()
            )
            client_id = data["client_id"]
        with transaction.atomic():
            config, _ = OAuthProviderConfig.objects.update_or_create(
                platform=request.auth.platform,
                defaults={
                    "mode": data["mode"],
                    "client_id": client_id,
                    "encrypted_client_secret": encrypted_secret,
                },
            )
            AuditEvent.objects.create(
                platform=request.auth.platform,
                actor_type="platform",
                actor_id=request.auth.credential_id,
                action="oauth.google_configuration.updated",
                object_type="oauth_provider_config",
                object_id=str(config.pk),
                details={"mode": config.mode, "client_id_configured": bool(config.client_id)},
                request_id=getattr(request, "request_id", ""),
            )
        return Response(
            {
                "mode": config.mode,
                "client_id": config.client_id,
                "redirect_uri": settings.IAM_GOOGLE_CALLBACK_URL,
                "has_client_secret": bool(config.encrypted_client_secret),
            }
        )
