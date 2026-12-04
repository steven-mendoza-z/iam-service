from __future__ import annotations

import hashlib
import hmac
import json
import uuid

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.roles.models import AuthorizationInvalidationOutbox, AuthorizationVersion

EVENT_BATCH_SIZE = 5000


def current_authorization_version(*, platform_id, user_id) -> int:
    version, _ = AuthorizationVersion.objects.get_or_create(
        platform_id=platform_id,
        user_id=user_id,
        defaults={"version": 0},
    )
    return version.version


@transaction.atomic
def record_authorization_change(*, platform_id, user_ids) -> list[dict]:
    """Bump affected platform/user counters and persist signed outbox events atomically."""
    changes = []
    for user_id in sorted({str(value) for value in user_ids}):
        version, _ = AuthorizationVersion.objects.select_for_update().get_or_create(
            platform_id=platform_id,
            user_id=user_id,
            defaults={"version": 0},
        )
        version.version += 1
        version.save(update_fields=["version", "updated_at"])
        changes.append(
            {
                "platform_id": str(platform_id),
                "sub": user_id,
                "new_version": version.version,
            }
        )

    batches = [
        changes[index : index + EVENT_BATCH_SIZE]
        for index in range(0, len(changes), EVENT_BATCH_SIZE)
    ]
    if not batches:
        batches = [[]]
    events = []
    secret = settings.IAM_GATEWAY_EVENT_SECRET
    from apps.platforms.models import WebhookSubscription
    from apps.roles.models import WebhookDelivery

    for batch in batches:
        unsigned = {
            "schema_version": 1,
            "operation_id": str(uuid.uuid4()),
            "changes": batch,
        }
        canonical = json.dumps(unsigned, separators=(",", ":"), sort_keys=True).encode("utf-8")
        signature = (
            hmac.new(secret.encode("utf-8"), canonical, hashlib.sha256).hexdigest()
            if secret
            else ""
        )
        event = {**unsigned, "signature": signature}
        outbox = AuthorizationInvalidationOutbox.objects.create(
            operation_id=event["operation_id"],
            event_payload=unsigned,
            platform_id=platform_id,
            next_attempt_at=timezone.now(),
        )
        subscriptions = WebhookSubscription.objects.filter(platform_id=platform_id, is_active=True)
        deliveries = [
            WebhookDelivery(event=outbox, subscription=subscription, next_attempt_at=timezone.now())
            for subscription in subscriptions
        ]
        WebhookDelivery.objects.bulk_create(deliveries)
        if not deliveries:
            AuthorizationInvalidationOutbox.objects.filter(pk=outbox.pk).update(
                delivered_at=timezone.now()
            )
        events.append(event)
    return events
