from __future__ import annotations

import hashlib
import hmac
import json
import re
import time

from django.conf import settings
from django.db import IntegrityError, transaction
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView


class _CachedMutationReplay(Exception):
    def __init__(self, record):
        self.record = record


class _IdempotencyConflict(APIException):
    status_code = 409
    default_detail = "This Idempotency-Key conflicts with another request."
    default_code = "idempotency_conflict"


class _IdempotencyInProgress(APIException):
    status_code = 409
    default_detail = "A request with this Idempotency-Key is still in progress."
    default_code = "idempotency_in_progress"


class GatewaySignedMutationPermission(BasePermission):
    message = "Role and permission mutations must be sent through the trusted API Gateway."

    def has_permission(self, request, view):
        secret = settings.IAM_GATEWAY_EVENT_SECRET
        if settings.DEBUG and not secret:
            return True
        timestamp = request.headers.get("X-IAM-Gateway-Timestamp", "")
        signature = request.headers.get("X-IAM-Gateway-Signature", "")
        try:
            issued_at = int(timestamp)
        except (TypeError, ValueError):
            return False
        if not secret or abs(int(time.time()) - issued_at) > 60:
            return False
        signed_message = (
            f"{timestamp}\n"
            f"{request.method.upper()}\n"
            f"{request.get_full_path()}\n"
            f"{request.headers.get('Idempotency-Key', '')}\n"
        ).encode() + request.body
        expected = (
            "sha256=" + hmac.new(secret.encode("utf-8"), signed_message, hashlib.sha256).hexdigest()
        )
        if not hmac.compare_digest(expected, signature):
            return False

        idempotency_key = request.headers.get("Idempotency-Key", "")
        if not re.fullmatch(r"[A-Za-z0-9._:-]{16,128}", idempotency_key):
            raise ValidationError(
                {"Idempotency-Key": "Provide a 16-128 character idempotency key."}
            )
        platform = getattr(request.auth, "platform", None)
        platform_id = getattr(platform, "pk", None) or getattr(request.user, "platform_id", None)
        actor_key = str(
            getattr(request.auth, "credential_id", None) or getattr(request.user, "pk", None) or ""
        )
        if not platform_id or not actor_key:
            return False
        fingerprint = hashlib.sha256(
            f"{request.method.upper()}\n{request.get_full_path()}\n".encode() + request.body
        ).hexdigest()

        from apps.roles.models import AuthorizationMutationIdempotency

        lookup = {
            "platform_id": platform_id,
            "actor_key": actor_key,
            "idempotency_key": idempotency_key,
        }
        existing = (
            AuthorizationMutationIdempotency.objects.select_for_update().filter(**lookup).first()
        )
        if existing:
            if not hmac.compare_digest(existing.request_fingerprint, fingerprint):
                raise _IdempotencyConflict(
                    "This Idempotency-Key was already used for a different request."
                )
            if existing.response_body is None or existing.response_status is None:
                raise _IdempotencyInProgress()
            request._gateway_idempotency_record = existing
            return True
        try:
            with transaction.atomic():
                record = AuthorizationMutationIdempotency.objects.create(
                    **lookup,
                    request_fingerprint=fingerprint,
                )
        except IntegrityError:
            existing = AuthorizationMutationIdempotency.objects.select_for_update().get(**lookup)
            if not hmac.compare_digest(existing.request_fingerprint, fingerprint):
                raise _IdempotencyConflict(
                    "This Idempotency-Key was already used for a different request."
                ) from None
            if existing.response_body is None or existing.response_status is None:
                raise _IdempotencyInProgress() from None
            request._gateway_idempotency_record = existing
            return True
        request._gateway_idempotency_record = record
        return True


class GatewayMutationMixin:
    """Wrap signed IAM mutations and their cached response in the DB transaction."""

    def dispatch(self, request, *args, **kwargs):
        with transaction.atomic():
            response = super().dispatch(request, *args, **kwargs)
            if not 200 <= response.status_code < 300:
                # DRF converts API exceptions into responses inside dispatch. Roll
                # back the idempotency reservation and any partial mutation.
                transaction.set_rollback(True)
            return response

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        record = getattr(request, "_gateway_idempotency_record", None)
        if record and record.response_body is not None:
            raise _CachedMutationReplay(record)

    def handle_exception(self, exc):
        if isinstance(exc, _CachedMutationReplay):
            return Response(exc.record.response_body, status=exc.record.response_status)
        return super().handle_exception(exc)

    def finalize_response(self, request, response, *args, **kwargs):
        finalized = super().finalize_response(request, response, *args, **kwargs)
        record = getattr(request, "_gateway_idempotency_record", None)
        if record and record.response_body is None and 200 <= finalized.status_code < 300:
            rendered = JSONRenderer().render(finalized.data)
            record.response_body = json.loads(rendered.decode("utf-8"))
            record.response_status = finalized.status_code
            record.save(update_fields=["response_body", "response_status", "updated_at"])
        return finalized


class GatewayMutationAPIView(GatewayMutationMixin, APIView):
    pass
