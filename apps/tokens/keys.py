import base64
import json
import uuid
from functools import lru_cache
from pathlib import Path

from django.db import transaction
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
import jwt


def _b64url(value: int) -> str:
    raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


@lru_cache(maxsize=1)
def _load_keys() -> tuple[str, dict[str, object], dict[str, object]]:
    active_kid = settings.IAM_JWT_ACTIVE_KID
    private_path = settings.IAM_JWT_PRIVATE_KEY_FILE
    public_dir = settings.IAM_JWT_PUBLIC_KEYS_DIR

    if private_path and public_dir:
        private_key = serialization.load_pem_private_key(
            Path(private_path).read_bytes(), password=None
        )
        if not isinstance(private_key, rsa.RSAPrivateKey):
            raise ImproperlyConfigured("IAM JWT signing key must be RSA.")
        public_keys = {
            path.stem: serialization.load_pem_public_key(path.read_bytes())
            for path in Path(public_dir).glob("*.pem")
        }
        active_public = public_keys.get(active_kid)
        if active_public is None:
            raise ImproperlyConfigured("The active IAM JWT public key is missing.")
        if active_public.public_numbers() != private_key.public_key().public_numbers():
            raise ImproperlyConfigured("The active IAM JWT key pair does not match.")
    elif settings.DEBUG or getattr(settings, "IAM_JWT_EPHEMERAL", False):
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public_keys = {active_kid: private_key.public_key()}
    else:
        raise ImproperlyConfigured("IAM JWT signing keys are not configured.")

    jwks = {
        "keys": [
            {
                "kty": "RSA",
                "use": "sig",
                "alg": "RS256",
                "kid": kid,
                "n": _b64url(key.public_numbers().n),
                "e": _b64url(key.public_numbers().e),
            }
            for kid, key in sorted(public_keys.items())
            if isinstance(key, rsa.RSAPublicKey)
        ]
    }
    if not jwks["keys"]:
        raise ImproperlyConfigured("No valid IAM JWT public keys are configured.")
    return active_kid, private_key, jwks


@transaction.atomic
def encode_access_token(*, session, now) -> str:
    active_kid, private_key, _ = _load_keys()
    from apps.roles.services import authorities_for_session
    from apps.roles.models import AuthorizationVersion

    version_row, _ = AuthorizationVersion.objects.get_or_create(
        platform_id=session.platform_id,
        user_id=session.user_id,
        defaults={"version": 0},
    )
    version_row = AuthorizationVersion.objects.select_for_update().get(pk=version_row.pk)

    issued_at = int(now.timestamp())
    payload = {
        "iss": settings.IAM_JWT_ISSUER,
        "sub": str(session.user_id),
        "aud": f"urn:iam:platform:{session.platform_id}",
        "iat": issued_at,
        "exp": issued_at + settings.IAM_ACCESS_TOKEN_TTL_SECONDS,
        "jti": str(uuid.uuid4()),
        "sid": str(session.pk),
        "platform_id": str(session.platform_id),
        "tenant_id": str(session.tenant_id) if session.tenant_id else None,
        "authz_version": version_row.version,
        **authorities_for_session(session),
    }
    return jwt.encode(payload, private_key, algorithm="RS256", headers={"kid": active_kid})


def decode_access_token(token: str) -> dict:
    try:
        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
        if not isinstance(kid, str):
            raise jwt.InvalidTokenError("Missing key id.")
        _, _, jwks = _load_keys()
        jwk = next((key for key in jwks["keys"] if key["kid"] == kid), None)
        if jwk is None:
            raise jwt.InvalidTokenError("Unknown key id.")
        public_key = jwt.PyJWK.from_dict(jwk, algorithm="RS256").key
        claims = jwt.decode(
            token,
            public_key,
            algorithms=["RS256"],
            issuer=settings.IAM_JWT_ISSUER,
            options={
                "require": ["iss", "sub", "aud", "iat", "exp", "jti", "sid"],
                "verify_aud": False,
            },
            leeway=60,
        )
        return claims
    except (jwt.PyJWTError, TypeError, ValueError) as exc:
        raise jwt.InvalidTokenError("Invalid access token.") from exc


def public_jwks() -> dict:
    _, _, jwks = _load_keys()
    return json.loads(json.dumps(jwks))
