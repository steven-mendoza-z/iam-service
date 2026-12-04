from __future__ import annotations

import time
import uuid

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.platforms.models import Platform, WebhookSubscription
from apps.roles.management.commands.dispatch_authz_outbox import Command as Dispatcher
from apps.roles.models import AuthorizationVersion


class Command(BaseCommand):
    help = (
        "Send one platform's current authorization-version snapshot to its webhook subscriptions."
    )

    def add_arguments(self, parser):
        parser.add_argument("--platform", required=True, help="Platform slug or UUID.")

    def handle(self, *args, **options):
        if not settings.IAM_OAUTH_ENCRYPTION_KEY:
            raise CommandError("Configure IAM_OAUTH_ENCRYPTION_KEY to decrypt webhook secrets.")
        platform = Platform.objects.filter(slug=options["platform"]).first()
        if platform is None:
            try:
                platform = Platform.objects.get(pk=options["platform"])
            except (Platform.DoesNotExist, ValueError) as exc:
                raise CommandError("Platform not found.") from exc
        versions = list(
            AuthorizationVersion.objects.filter(platform=platform)
            .exclude(version=0)
            .order_by("user_id")
            .values("user_id", "version")
        )
        if len(versions) > 50000:
            raise CommandError(
                "Snapshot exceeds the 50,000-context limit; use the paged reconciliation protocol."
            )
        payload = {
            "schema_version": 1,
            "operation_id": str(uuid.uuid4()),
            "platform_id": str(platform.pk),
            "watermark": int(time.time()),
            "versions": [
                {"sub": str(row["user_id"]), "new_version": row["version"]} for row in versions
            ],
            "complete": True,
        }
        subscriptions = WebhookSubscription.objects.filter(platform=platform, is_active=True)
        delivered = 0
        for subscription in subscriptions:
            try:
                Dispatcher._post_event(
                    subscription.url,
                    payload,
                    subscription.encrypted_secret,
                    "authorization.snapshot",
                )
            except Exception as exc:
                raise CommandError(
                    f"Snapshot delivery failed for webhook {subscription.pk}: {type(exc).__name__}."
                ) from exc
            delivered += 1
        self.stdout.write(
            f"Reconciled {len(versions)} authorization contexts to {delivered} webhook(s)."
        )
