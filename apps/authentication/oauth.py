import base64
import hashlib
import hmac
import json
import secrets
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta

import jwt
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed, ValidationError

from apps.accounts.models import PlatformUser
from apps.audit.models import AuditEvent
from apps.authentication.models import (
    ExternalIdentity,
    OAuthLoginTicket,
    OAuthProviderConfig,
    OAuthTransaction,
)
from apps.authentication.services import link_external_identity
from apps.common.email import normalize_email

GOOGLE_AUTHORIZATION_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = {"https://accounts.google.com", "accounts.google.com"}


def _token_hash(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _b64url(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _google_credentials(platform):
    config = OAuthProviderConfig.objects.filter(platform=platform).first()
    mode = config.mode if config else "shared"
    if mode == "shared":
        client_id = settings.IAM_GOOGLE_CLIENT_ID
        client_secret = settings.IAM_GOOGLE_CLIENT_SECRET
    elif config and config.client_id and config.encrypted_client_secret:
        try:
            from cryptography.fernet import Fernet, InvalidToken

            key = settings.IAM_OAUTH_ENCRYPTION_KEY
            client_id = config.client_id
            client_secret = (
                Fernet(key.encode()).decrypt(config.encrypted_client_secret.encode()).decode()
            )
        except (InvalidToken, ValueError, TypeError) as exc:
            raise ImproperlyConfigured(
                "Platform OAuth credentials could not be decrypted."
            ) from exc
    else:
        raise ImproperlyConfigured("Platform OAuth credentials are incomplete.")
    if not client_id or not client_secret or not settings.IAM_GOOGLE_CALLBACK_URL:
        raise ImproperlyConfigured("Google OAuth is not configured.")
    return client_id, client_secret


def _allowed_return_url(platform, return_url):
    allowed = platform.settings.get("allowed_redirect_uris", [])
    return isinstance(allowed, list) and return_url in allowed


@transaction.atomic
def start_google_transaction(*, platform, return_url, code_challenge):
    if not _allowed_return_url(platform, return_url):
        raise ValidationError({"return_url": "Return URL is not registered for this platform."})
    client_id, _ = _google_credentials(platform)
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    provider_code_verifier = secrets.token_urlsafe(64)
    provider_code_challenge = _b64url(
        hashlib.sha256(provider_code_verifier.encode("ascii")).digest()
    )
    now = timezone.now()
    OAuthTransaction.objects.create(
        platform=platform,
        state_hash=_token_hash(state),
        nonce=_token_hash(nonce),
        code_challenge=code_challenge,
        provider_code_verifier=provider_code_verifier,
        return_url=return_url,
        expires_at=now + timedelta(minutes=5),
    )
    params = {
        "client_id": client_id,
        "redirect_uri": settings.IAM_GOOGLE_CALLBACK_URL,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": provider_code_challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    return {"authorization_url": f"{GOOGLE_AUTHORIZATION_URL}?{urllib.parse.urlencode(params)}"}


def _post_form(url, values):
    request = urllib.request.Request(
        url,
        data=urllib.parse.urlencode(values).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            return json.loads(response.read())
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise AuthenticationFailed("Google login could not be completed.") from exc


def _verify_google_id_token(raw_token, *, client_id, expected_nonce_hash):
    try:
        header = jwt.get_unverified_header(raw_token)
        if header.get("alg") != "RS256" or not header.get("kid"):
            raise jwt.InvalidTokenError("Unsupported Google signing key.")
        jwks_client = jwt.PyJWKClient(GOOGLE_JWKS_URL, timeout=8, lifespan=300)
        signing_key = jwks_client.get_signing_key_from_jwt(raw_token)
        claims = jwt.decode(
            raw_token,
            signing_key.key,
            algorithms=["RS256"],
            audience=client_id,
            options={"require": ["iss", "sub", "aud", "exp", "iat", "nonce"]},
            leeway=60,
        )
    except (jwt.PyJWTError, urllib.error.URLError, TimeoutError) as exc:
        raise AuthenticationFailed("Google identity token is invalid.") from exc
    if claims.get("iss") not in GOOGLE_ISSUERS:
        raise AuthenticationFailed("Google identity token is invalid.")
    if not hmac.compare_digest(_token_hash(claims.get("nonce", "")), expected_nonce_hash):
        raise AuthenticationFailed("Google login state is invalid.")
    if claims.get("email_verified") is not True or not claims.get("email"):
        raise AuthenticationFailed("Google requires a verified email address.")
    return claims


def _consume_google_identity(transaction_record, code):
    client_id, client_secret = _google_credentials(transaction_record.platform)
    payload = _post_form(
        GOOGLE_TOKEN_URL,
        {
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": settings.IAM_GOOGLE_CALLBACK_URL,
            "grant_type": "authorization_code",
            "code_verifier": transaction_record.provider_code_verifier,
        },
    )
    if not payload.get("id_token"):
        raise AuthenticationFailed("Google did not return an identity token.")
    transaction_record.provider_code_verifier = ""
    transaction_record.save(update_fields=["provider_code_verifier"])
    claims = _verify_google_id_token(
        payload["id_token"], client_id=client_id, expected_nonce_hash=transaction_record.nonce
    )
    now = timezone.now()
    email = claims["email"].strip()
    normalized_email = normalize_email(email)
    external = (
        ExternalIdentity.objects.select_related("user")
        .filter(
            platform=transaction_record.platform,
            provider="google",
            provider_subject=claims["sub"],
        )
        .first()
    )
    if external:
        user = external.user
        if not user.is_active or user.is_suspended:
            raise AuthenticationFailed("Google login is unavailable.")
    else:
        user = PlatformUser.objects.filter(
            platform=transaction_record.platform,
            normalized_email=normalized_email,
        ).first()
        if user:
            if not user.is_active or user.is_suspended:
                raise AuthenticationFailed("Google login is unavailable.")
            if user.email_verified_at is None:
                raise AuthenticationFailed("Link this Google account after verifying your email.")
            link_external_identity(
                platform=transaction_record.platform,
                user=user,
                provider="google",
                provider_subject=claims["sub"],
                email=email,
                email_verified_at=now,
                request_id="",
            )
        else:
            user = PlatformUser.objects.create_user(
                platform=transaction_record.platform,
                email=email,
                password=None,
                display_name=str(claims.get("name") or "")[:200],
                is_active=True,
                email_verified_at=now,
            )
            link_external_identity(
                platform=transaction_record.platform,
                user=user,
                provider="google",
                provider_subject=claims["sub"],
                email=email,
                email_verified_at=now,
            )
    return user


@transaction.atomic
def complete_google_transaction(*, state, code, request_id=""):
    now = timezone.now()
    record = (
        OAuthTransaction.objects.select_for_update()
        .select_related("platform")
        .filter(state_hash=_token_hash(state), consumed_at__isnull=True, expires_at__gt=now)
        .first()
    )
    if record is None:
        raise AuthenticationFailed("Google login transaction is invalid or expired.")
    record.consumed_at = now
    record.save(update_fields=["consumed_at"])
    user = _consume_google_identity(record, code)
    ticket = secrets.token_urlsafe(32)
    OAuthLoginTicket.objects.create(
        platform=record.platform,
        user=user,
        token_hash=_token_hash(ticket),
        code_challenge=record.code_challenge,
        return_url=record.return_url,
        expires_at=now + timedelta(seconds=60),
    )
    AuditEvent.objects.create(
        platform=record.platform,
        actor_type="user",
        actor_id=str(user.pk),
        action="auth.google_login.completed",
        object_type="platform_user",
        object_id=str(user.pk),
        request_id=request_id,
    )
    return record.return_url, ticket


@transaction.atomic
def consume_google_cancellation(*, state):
    record = (
        OAuthTransaction.objects.select_for_update()
        .filter(
            state_hash=_token_hash(state), consumed_at__isnull=True, expires_at__gt=timezone.now()
        )
        .first()
    )
    if record is None:
        return None
    record.consumed_at = timezone.now()
    record.provider_code_verifier = ""
    record.save(update_fields=["consumed_at", "provider_code_verifier"])
    return record.return_url


@transaction.atomic
def exchange_google_ticket(*, platform_credential, raw_ticket, code_verifier, request_id=""):
    ticket = (
        OAuthLoginTicket.objects.select_for_update()
        .select_related("platform", "user")
        .filter(
            token_hash=_token_hash(raw_ticket),
            platform=platform_credential.platform,
            consumed_at__isnull=True,
            expires_at__gt=timezone.now(),
        )
        .first()
    )
    if ticket is None:
        raise AuthenticationFailed("Login ticket is invalid or expired.")
    calculated = _b64url(hashlib.sha256(code_verifier.encode()).digest())
    if not hmac.compare_digest(calculated, ticket.code_challenge):
        raise AuthenticationFailed("Login ticket is invalid or expired.")
    if not ticket.user.is_active or ticket.user.email_verified_at is None:
        raise AuthenticationFailed("Login ticket is invalid or expired.")
    ticket.consumed_at = timezone.now()
    ticket.save(update_fields=["consumed_at"])
    return ticket.user, ticket.return_url
