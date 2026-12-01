import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.tenants.models import Membership, Tenant
from apps.tokens.keys import encode_access_token
from apps.tokens.models import AuthSession, RefreshToken

_UNCHANGED_TENANT = object()


class InvalidRefreshToken(Exception):
    pass


class InvalidTenantContext(Exception):
    pass


def _token_hash(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _audit(*, session, action: str, result: str = "success", request_id: str = "") -> None:
    AuditEvent.objects.create(
        platform=session.platform,
        tenant=session.tenant,
        actor_type="user",
        actor_id=str(session.user_id),
        action=action,
        object_type="auth_session",
        object_id=str(session.pk),
        result=result,
        request_id=request_id,
    )


def _new_refresh_token(session, now):
    raw_token = secrets.token_urlsafe(48)
    RefreshToken.objects.create(
        session=session,
        token_hash=_token_hash(raw_token),
        expires_at=session.expires_at,
    )
    return raw_token


def _credentials(session, refresh_token, now):
    return {
        "access_token": encode_access_token(session=session, now=now),
        "token_type": "Bearer",
        "expires_in": settings.IAM_ACCESS_TOKEN_TTL_SECONDS,
        "session_id": str(session.pk),
        "refresh_token": refresh_token,
        "context": {
            "platform_id": str(session.platform_id),
            "tenant_id": str(session.tenant_id) if session.tenant_id else None,
        },
    }


@transaction.atomic
def create_session(*, user, tenant=None, request_id="", authentication_method="password"):
    now = timezone.now()
    session = AuthSession.objects.create(
        platform=user.platform,
        user=user,
        tenant=tenant,
        expires_at=now + timedelta(seconds=settings.IAM_SESSION_TTL_SECONDS),
    )
    refresh_token = _new_refresh_token(session, now)
    _audit(session=session, action="auth.session.created", request_id=request_id)
    _audit(
        session=session,
        action=f"auth.{authentication_method}_login",
        request_id=request_id,
    )
    return _credentials(session, refresh_token, now)


def _session_is_allowed(session, now):
    return (
        session.revoked_at is None
        and session.expires_at > now
        and session.platform.status == "active"
        and session.user.is_active
        and session.user.email_verified_at is not None
        and session.user.platform_id == session.platform_id
        and (
            session.tenant_id is None
            or (
                session.tenant.status == Tenant.Status.ACTIVE
                and Membership.objects.filter(
                    platform_id=session.platform_id,
                    tenant_id=session.tenant_id,
                    user_id=session.user_id,
                    status=Membership.Status.ACTIVE,
                ).exists()
            )
        )
    )


def _revoke_session(session, now):
    session.revoked_at = now
    session.save(update_fields=["revoked_at"])
    session.refresh_tokens.filter(revoked_at__isnull=True).update(revoked_at=now)


def rotate_refresh_token(
    *, raw_token, request_id="", expected_session_id=None, tenant_id=_UNCHANGED_TENANT
):
    now = timezone.now()
    rejected = False
    credentials = None
    with transaction.atomic():
        try:
            token = (
                RefreshToken.objects.select_for_update()
                .select_related("session__platform", "session__user", "session__tenant")
                .get(token_hash=_token_hash(raw_token))
            )
        except RefreshToken.DoesNotExist as exc:
            raise InvalidRefreshToken from exc

        session = AuthSession.objects.select_for_update().get(pk=token.session_id)
        if expected_session_id and str(session.pk) != str(expected_session_id):
            raise InvalidRefreshToken

        if token.consumed_at is not None:
            _revoke_session(session, now)
            _audit(
                session=session,
                action="auth.refresh.reuse_detected",
                result="failure",
                request_id=request_id,
            )
            rejected = True
        elif (
            token.revoked_at is not None
            or token.expires_at <= now
            or not _session_is_allowed(session, now)
        ):
            _revoke_session(session, now)
            _audit(
                session=session,
                action="auth.refresh.rejected",
                result="failure",
                request_id=request_id,
            )
            rejected = True
        else:
            if tenant_id is not _UNCHANGED_TENANT:
                if tenant_id is None:
                    session.tenant = None
                else:
                    try:
                        tenant = Tenant.objects.get(
                            pk=tenant_id,
                            platform_id=session.platform_id,
                            status=Tenant.Status.ACTIVE,
                            memberships__user_id=session.user_id,
                            memberships__status=Membership.Status.ACTIVE,
                        )
                    except Tenant.DoesNotExist as exc:
                        raise InvalidTenantContext from exc
                    session.tenant = tenant

            token.consumed_at = now
            token.save(update_fields=["consumed_at"])
            session.last_used_at = now
            session.save(update_fields=["tenant", "last_used_at"])
            replacement = _new_refresh_token(session, now)
            action = (
                "auth.tenant_context.changed"
                if tenant_id is not _UNCHANGED_TENANT
                else "auth.refresh.rotated"
            )
            _audit(session=session, action=action, request_id=request_id)
            credentials = _credentials(session, replacement, now)
    if rejected:
        raise InvalidRefreshToken
    return credentials


def revoke_session(*, raw_token, request_id=""):
    now = timezone.now()
    with transaction.atomic():
        try:
            token = (
                RefreshToken.objects.select_for_update()
                .select_related("session")
                .get(token_hash=_token_hash(raw_token))
            )
        except RefreshToken.DoesNotExist as exc:
            raise InvalidRefreshToken from exc
        session = AuthSession.objects.select_for_update().get(pk=token.session_id)
        if session.revoked_at is None and (
            token.consumed_at is not None or token.revoked_at is not None
        ):
            raise InvalidRefreshToken
        if session.revoked_at is None:
            _revoke_session(session, now)
            _audit(session=session, action="auth.session.revoked", request_id=request_id)
