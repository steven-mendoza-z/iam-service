from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
import urllib.error
import urllib.request
import uuid
from datetime import timedelta
from urllib.parse import urlsplit

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.roles.models import AuthorizationInvalidationOutbox


logger = logging.getLogger(__name__)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


class Command(BaseCommand):
    help = "Retry delivery of durable IAM authorization invalidation events to Gateway."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true", help="Keep polling for pending outbox events.")
        parser.add_argument("--batch-size", type=int, default=50)
        parser.add_argument("--sleep-seconds", type=float, default=2.0)

    def handle(self, *args, **options):
        if not settings.IAM_GATEWAY_EVENT_SECRET or not settings.IAM_GATEWAY_EVENT_URLS:
            raise CommandError("Configure IAM_GATEWAY_EVENT_SECRET and IAM_GATEWAY_EVENT_URLS first.")
        if any(urlsplit(url).scheme != "https" for url in settings.IAM_GATEWAY_EVENT_URLS):
            raise CommandError("Gateway event endpoints must use HTTPS.")
        if options["batch_size"] < 1 or options["batch_size"] > 500:
            raise CommandError("batch-size must be between 1 and 500.")

        while True:
            delivered, failed = self.dispatch_batch(options["batch_size"])
            if delivered or failed:
                self.stdout.write(f"Delivered {delivered}; retry scheduled for {failed} event(s).")
            if not options["loop"]:
                return
            if not delivered and not failed:
                time.sleep(max(0.2, options["sleep_seconds"]))

    def dispatch_batch(self, batch_size: int) -> tuple[int, int]:
        now = timezone.now()
        claim_token = uuid.uuid4()
        with transaction.atomic():
            pending = list(
                AuthorizationInvalidationOutbox.objects.select_for_update(skip_locked=True)
                .filter(delivered_at__isnull=True, next_attempt_at__lte=now)
                .filter(Q(claimed_until__isnull=True) | Q(claimed_until__lt=now))
                .order_by("created_at")[:batch_size]
            )
            ids = [item.pk for item in pending]
            if ids:
                AuthorizationInvalidationOutbox.objects.filter(pk__in=ids).update(
                    claim_token=claim_token,
                    claimed_until=now + timedelta(minutes=2),
                )

        delivered = failed = 0
        for item in pending:
            try:
                for url in settings.IAM_GATEWAY_EVENT_URLS:
                    self._post_event(url, item.event_payload)
            except Exception as exc:
                failed += 1
                attempts = item.attempts + 1
                delay = min(300, 2 ** min(attempts, 8))
                AuthorizationInvalidationOutbox.objects.filter(
                    pk=item.pk, claim_token=claim_token, delivered_at__isnull=True
                ).update(
                    attempts=attempts,
                    next_attempt_at=timezone.now() + timedelta(seconds=delay),
                    claimed_until=None,
                    claim_token=None,
                    last_error_code=str(getattr(exc, "code", "delivery_failed"))[:64],
                    updated_at=timezone.now(),
                )
                logger.warning("Gateway invalidation delivery pending operation=%s error=%s", item.operation_id, type(exc).__name__)
            else:
                delivered += 1
                AuthorizationInvalidationOutbox.objects.filter(
                    pk=item.pk, claim_token=claim_token, delivered_at__isnull=True
                ).update(
                    attempts=item.attempts + 1,
                    delivered_at=timezone.now(),
                    claimed_until=None,
                    claim_token=None,
                    last_error_code="",
                    updated_at=timezone.now(),
                )
        return delivered, failed

    @staticmethod
    def _post_event(url: str, event: dict) -> None:
        body = json.dumps(event, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        timestamp = str(int(time.time()))
        signature = hmac.new(
            settings.IAM_GATEWAY_EVENT_SECRET.encode("utf-8"),
            timestamp.encode("ascii") + b"." + body,
            hashlib.sha256,
        ).hexdigest()
        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-IAM-Timestamp": timestamp,
                "X-IAM-Signature": f"sha256={signature}",
            },
        )
        opener = urllib.request.build_opener(_NoRedirect())
        try:
            with opener.open(request, timeout=settings.IAM_GATEWAY_EVENT_TIMEOUT_SECONDS) as response:
                if not 200 <= response.status < 300:
                    raise RuntimeError(f"gateway_http_{response.status}")
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"gateway_http_{exc.code}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError("gateway_unreachable") from exc
