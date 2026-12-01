from django.db import transaction

from apps.audit.models import AuditEvent
from apps.authentication.models import ExternalIdentity


@transaction.atomic
def link_external_identity(
    *,
    platform,
    user,
    provider,
    provider_subject,
    email="",
    email_verified_at=None,
    actor_type="system",
    actor_id="",
    request_id="",
):
    """Persist an identity link and its audit event atomically.

    Callers must verify the provider response and apply the account-linking policy first.
    """
    identity = ExternalIdentity.objects.create(
        platform=platform,
        user=user,
        provider=provider,
        provider_subject=provider_subject,
        email=email,
        email_verified_at=email_verified_at,
    )
    AuditEvent.objects.create(
        platform=platform,
        actor_type=actor_type,
        actor_id=actor_id,
        action="external_identity.linked",
        object_type="external_identity",
        object_id=str(identity.pk),
        request_id=request_id,
        details={"provider": provider},
    )
    return identity
