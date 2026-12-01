from django.utils import timezone
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import BasePermission

from apps.platforms.models import PlatformCredential


class PlatformCredentialAuthentication(BaseAuthentication):
    keyword = b"bearer"

    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if not parts or parts[0].lower() != self.keyword:
            return None
        if len(parts) != 2:
            raise AuthenticationFailed("Invalid platform credentials.")

        try:
            token = parts[1].decode("ascii")
            prefix, value = token.split("_", 1)
            credential_id, secret = value.split(".", 1)
            if prefix != "psk" or not credential_id or not secret:
                raise ValueError
            credential = PlatformCredential.objects.select_related("platform").get(
                credential_id=credential_id
            )
        except (UnicodeDecodeError, ValueError, PlatformCredential.DoesNotExist):
            raise AuthenticationFailed("Invalid platform credentials.") from None

        if not credential.can_authenticate() or not credential.matches_secret(secret):
            raise AuthenticationFailed("Invalid platform credentials.")

        PlatformCredential.objects.filter(pk=credential.pk).update(last_used_at=timezone.now())
        return credential, credential

    def authenticate_header(self, request):
        return "Bearer"


class PlatformScopePermission(BasePermission):
    """Enforce the scope selected for the current HTTP method."""

    def has_permission(self, request, view):
        required_scope = view.scope_by_method.get(request.method)
        return bool(
            required_scope
            and getattr(request.auth, "platform_id", None)
            and required_scope in request.auth.scopes
        )
