from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import socket
import time
import urllib.error
import urllib.request
import uuid
from datetime import timedelta
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.roles.models import AuthorizationInvalidationOutbox, WebhookDelivery

logger = logging.getLogger(__name__)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


class Command(BaseCommand):
    help = "Deliver authorization invalidations to platform webhook subscriptions."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true")
        parser.add_argument("--batch-size", type=int, default=50)
        parser.add_argument("--sleep-seconds", type=float, default=2.0)

    def handle(self, *args, **options):
        if not settings.IAM_OAUTH_ENCRYPTION_KEY:
            raise CommandError("Configure IAM_OAUTH_ENCRYPTION_KEY to decrypt webhook secrets.")
        if options["batch_size"] < 1 or options["batch_size"] > 500:
            raise CommandError("batch-size must be between 1 and 500.")
        while True:
            delivered, failed = self.dispatch_batch(options["batch_size"])
            if delivered or failed:
                self.stdout.write(
                    f"Delivered {delivered}; retry scheduled for {failed} webhook(s)."
                )
            if not options["loop"]:
                return
            if not delivered and not failed:
                time.sleep(max(0.2, options["sleep_seconds"]))

    def dispatch_batch(self, batch_size: int) -> tuple[int, int]:
        now, token = timezone.now(), uuid.uuid4()
        with transaction.atomic():
            rows = list(
                WebhookDelivery.objects.select_for_update(skip_locked=True)
                .select_related("event", "subscription")
                .filter(delivered_at__isnull=True, next_attempt_at__lte=now)
                .filter(Q(claimed_until__isnull=True) | Q(claimed_until__lt=now))
                .order_by("created_at")[:batch_size]
            )
            WebhookDelivery.objects.filter(pk__in=[row.pk for row in rows]).update(
                claim_token=token, claimed_until=now + timedelta(minutes=2)
            )
        delivered = failed = 0
        for row in rows:
            try:
                if row.subscription.is_active:
                    self._post_event(
                        row.subscription.url,
                        row.event.event_payload,
                        row.subscription.encrypted_secret,
                    )
                WebhookDelivery.objects.filter(pk=row.pk, claim_token=token).update(
                    attempts=row.attempts + 1,
                    delivered_at=timezone.now(),
                    claimed_until=None,
                    claim_token=None,
                    last_error_code="",
                    updated_at=timezone.now(),
                )
                delivered += 1
            except Exception as exc:
                failed += 1
                attempts = row.attempts + 1
                WebhookDelivery.objects.filter(pk=row.pk, claim_token=token).update(
                    attempts=attempts,
                    next_attempt_at=timezone.now()
                    + timedelta(seconds=min(3600, 2 ** min(attempts, 10))),
                    claimed_until=None,
                    claim_token=None,
                    last_error_code=str(getattr(exc, "code", "delivery_failed"))[:64],
                    updated_at=timezone.now(),
                )
                logger.warning(
                    "Webhook delivery pending id=%s error=%s", row.pk, type(exc).__name__
                )
        # Mark legacy event-level status for observability and reconciliation.
        AuthorizationInvalidationOutbox.objects.filter(
            delivered_at__isnull=True, deliveries__isnull=False
        ).exclude(deliveries__delivered_at__isnull=True).update(delivered_at=timezone.now())
        return delivered, failed

    @staticmethod
    def _validate_destination(url: str) -> None:
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username
            or parts.password
            or parts.query
            or parts.fragment
        ):
            raise RuntimeError("invalid_webhook_url")
        try:
            addresses = {
                item[4][0]
                for item in socket.getaddrinfo(
                    parts.hostname, parts.port or 443, type=socket.SOCK_STREAM
                )
            }
            if not addresses or any(
                not ipaddress.ip_address(address).is_global for address in addresses
            ):
                raise RuntimeError("webhook_destination_not_public")
        except socket.gaierror as exc:
            raise RuntimeError("webhook_dns_failed") from exc

    @classmethod
    def _post_event(
        cls,
        url: str,
        event: dict,
        encrypted_secret: str,
        event_type: str = "authorization.invalidated",
    ) -> None:
        cls._validate_destination(url)
        secret = Fernet(settings.IAM_OAUTH_ENCRYPTION_KEY.encode("utf-8")).decrypt(
            encrypted_secret.encode("ascii")
        )
        body = json.dumps(event, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        timestamp = str(int(time.time()))
        signature = hmac.new(
            secret, timestamp.encode("ascii") + b"." + body, hashlib.sha256
        ).hexdigest()
        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-IAM-Event": event_type,
                "X-IAM-Event-Id": event["operation_id"],
                "X-IAM-Timestamp": timestamp,
                "X-IAM-Signature": f"sha256={signature}",
            },
        )
        try:
            with urllib.request.build_opener(_NoRedirect()).open(
                request, timeout=settings.IAM_GATEWAY_EVENT_TIMEOUT_SECONDS
            ) as response:
                if not 200 <= response.status < 300:
                    raise RuntimeError(f"webhook_http_{response.status}")
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"webhook_http_{exc.code}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError("webhook_unreachable") from exc
