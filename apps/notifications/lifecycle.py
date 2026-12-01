import hashlib

from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed

from apps.accounts.models import PlatformUser
from apps.audit.models import AuditEvent
from apps.common.email import normalize_email
from apps.notifications.models import EmailAction
from apps.notifications.services import send_platform_email
from apps.tokens.models import AuthSession


def _action_return_url(platform):
    url = platform.settings.get("auth_action_redirect_uri", "")
    if url not in platform.settings.get("allowed_redirect_uris", []):
        return ""
    return url


@transaction.atomic
def register_user(*, platform, email, password, display_name="", request_id=""):
    validate_password(password)
    return_url = _action_return_url(platform)
    if not return_url:
        return
    normalized_email = normalize_email(email)
    user = PlatformUser.objects.filter(platform=platform, normalized_email=normalized_email).first()
    if user:
        from django.contrib.auth.hashers import make_password

        make_password(password)
        return
    user = PlatformUser.objects.create_user(
        platform=platform,
        email=email.strip(),
        password=password,
        is_active=False,
        display_name=display_name,
    )
    send_platform_email(
        platform=platform,
        purpose=EmailAction.Purpose.VERIFY_EMAIL,
        recipient=user.email,
        return_url=return_url,
        display_name=user.display_name,
    )


@transaction.atomic
def request_email_action(*, platform, email, purpose):
    return_url = _action_return_url(platform)
    if not return_url:
        return
    user = PlatformUser.objects.filter(
        platform=platform,
        normalized_email=normalize_email(email),
        is_active=(purpose == EmailAction.Purpose.PASSWORD_RESET),
    ).first()
    if user is None:
        return
    if purpose == EmailAction.Purpose.PASSWORD_RESET and user.email_verified_at is None:
        return
    if purpose == EmailAction.Purpose.VERIFY_EMAIL and user.email_verified_at is not None:
        return
    send_platform_email(
        platform=platform,
        purpose=purpose,
        recipient=user.email,
        return_url=return_url,
        display_name=user.display_name,
    )


def _consume_action(*, platform, raw_token, purpose):
    action = (
        EmailAction.objects.select_for_update()
        .select_related("user")
        .filter(
            platform=platform,
            token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),
            purpose=purpose,
            consumed_at__isnull=True,
            expires_at__gt=timezone.now(),
        )
        .first()
    )
    if action is None:
        raise AuthenticationFailed("Action token is invalid or expired.")
    action.consumed_at = timezone.now()
    action.save(update_fields=["consumed_at"])
    return action


@transaction.atomic
def verify_email(*, platform, raw_token, request_id=""):
    action = _consume_action(
        platform=platform, raw_token=raw_token, purpose=EmailAction.Purpose.VERIFY_EMAIL
    )
    user = action.user
    if user.is_suspended:
        raise AuthenticationFailed("Action token is invalid or expired.")
    user.email_verified_at = timezone.now()
    user.is_active = True
    user.save(update_fields=["email_verified_at", "is_active", "updated_at"])
    AuditEvent.objects.create(
        platform=platform,
        actor_type="user",
        actor_id=str(user.pk),
        action="auth.email_verified",
        object_type="platform_user",
        object_id=str(user.pk),
        request_id=request_id,
    )


@transaction.atomic
def reset_password(*, platform, raw_token, new_password, request_id=""):
    action = _consume_action(
        platform=platform, raw_token=raw_token, purpose=EmailAction.Purpose.PASSWORD_RESET
    )
    user = action.user
    validate_password(new_password, user=user)
    user.set_password(new_password)
    user.save(update_fields=["password", "updated_at"])
    now = timezone.now()
    sessions = AuthSession.objects.select_for_update().filter(user=user, revoked_at__isnull=True)
    session_ids = list(sessions.values_list("pk", flat=True))
    sessions.update(revoked_at=now)
    from apps.tokens.models import RefreshToken

    RefreshToken.objects.filter(session_id__in=session_ids, revoked_at__isnull=True).update(
        revoked_at=now
    )
    AuditEvent.objects.create(
        platform=platform,
        actor_type="user",
        actor_id=str(user.pk),
        action="auth.password_reset",
        object_type="platform_user",
        object_id=str(user.pk),
        request_id=request_id,
    )
