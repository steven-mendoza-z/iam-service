from __future__ import annotations

import hashlib
import hmac
import json
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit, urlunsplit

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.roles.models import AuthorizationVersion


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


class Command(BaseCommand):
    help = "Rebuild Gateway authorization-version registries from IAM's durable version table."

    def handle(self, *args, **options):
        if not settings.IAM_GATEWAY_EVENT_SECRET or not settings.IAM_GATEWAY_EVENT_URLS:
            raise CommandError("Configure IAM_GATEWAY_EVENT_SECRET and IAM_GATEWAY_EVENT_URLS first.")
        versions = list(
            AuthorizationVersion.objects.exclude(version=0)
            .order_by("platform_id", "user_id")
            .values("platform_id", "user_id", "version")
        )
        if len(versions) > 50000:
            raise CommandError("Snapshot exceeds the 50,000-context Gateway limit; use the paged reconciliation protocol.")
        payload = {
            "schema_version": 1,
            "watermark": int(time.time()),
            "versions": [
                {
                    "platform_id": str(item["platform_id"]),
                    "sub": str(item["user_id"]),
                    "new_version": item["version"],
                }
                for item in versions
            ],
            "complete": True,
        }
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        timestamp = str(int(time.time()))
        signature = hmac.new(
            settings.IAM_GATEWAY_EVENT_SECRET.encode("utf-8"),
            timestamp.encode("ascii") + b"." + body,
            hashlib.sha256,
        ).hexdigest()
        opener = urllib.request.build_opener(_NoRedirect())
        for event_url in settings.IAM_GATEWAY_EVENT_URLS:
            parsed = urlsplit(event_url)
            if parsed.scheme != "https" or not parsed.path.endswith("/internal/authz/events"):
                raise CommandError("Each IAM_GATEWAY_EVENT_URL must end with /internal/authz/events.")
            reconcile_url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path.removesuffix("events") + "reconcile", "", ""))
            request = urllib.request.Request(
                reconcile_url,
                data=body,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "X-IAM-Timestamp": timestamp,
                    "X-IAM-Signature": f"sha256={signature}",
                },
            )
            try:
                with opener.open(request, timeout=settings.IAM_GATEWAY_EVENT_TIMEOUT_SECONDS) as response:
                    if not 200 <= response.status < 300:
                        raise CommandError(f"Gateway reconciliation failed with HTTP {response.status}.")
            except urllib.error.HTTPError as exc:
                raise CommandError(f"Gateway reconciliation failed with HTTP {exc.code}.") from exc
            except urllib.error.URLError as exc:
                raise CommandError("Gateway reconciliation endpoint is unreachable.") from exc
        self.stdout.write(f"Reconciled {len(versions)} authorization contexts on {len(settings.IAM_GATEWAY_EVENT_URLS)} Gateway endpoint(s).")
