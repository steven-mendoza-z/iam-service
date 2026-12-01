from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed

from apps.platforms.authentication import PlatformCredentialAuthentication
from apps.tokens.authentication import IAMAccessTokenAuthentication


class PlatformOrUserAuthentication(BaseAuthentication):
    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if not parts or parts[0].lower() != b"bearer" or len(parts) != 2:
            return None
        token = parts[1]
        if token.startswith(b"psk_"):
            return PlatformCredentialAuthentication().authenticate(request)
        try:
            return IAMAccessTokenAuthentication().authenticate(request)
        except AuthenticationFailed:
            raise

    def authenticate_header(self, request):
        return "Bearer"
