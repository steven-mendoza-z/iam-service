import hashlib
import secrets
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import AuthenticationFailed, NotFound, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.models import AuditEvent
from apps.common.email import normalize_email
from apps.notifications.models import EmailTemplate, Invitation
from apps.notifications.serializers import (
    EmailTemplateSerializer,
    InvitationAcceptSerializer,
    InvitationCreateSerializer,
    TemplateTestDeliverySerializer,
)
from apps.notifications.services import (
    _default_template,
    append_action_params,
    send_templated_email,
)
from apps.platforms.authentication import PlatformScopePermission
from apps.roles.authz import record_authorization_change
from apps.roles.models import Role, TenantRoleAssignment
from apps.roles.services import replace_tenant_roles
from apps.tenants.models import Membership, Tenant
from apps.tokens.authentication import IAMAccessTokenAuthentication

ALLOWED_VARIABLES = ["display_name", "email", "platform_name", "tenant_name", "action_url"]


class PlatformEmailTemplateView(APIView):
    permission_classes = [IsAuthenticated, PlatformScopePermission]
    scope_by_method = {"GET": "platform:templates:read", "PUT": "platform:templates:write"}

    def get(self, request, purpose):
        if purpose not in EmailTemplate.Purpose.values:
            raise NotFound("Email template is unavailable.")
        template = (
            EmailTemplate.objects.filter(platform=request.auth.platform, purpose=purpose)
            .order_by("-version")
            .first()
        )
        template = (
            EmailTemplate.objects.filter(
                platform=request.auth.platform, purpose=purpose, status="active"
            ).first()
            or template
        )
        if template:
            return Response(
                EmailTemplateSerializer(template).data | {"allowed_variables": ALLOWED_VARIABLES}
            )
        subject, html_body = _default_template(purpose)
        return Response(
            {
                "purpose": purpose,
                "version": None,
                "subject": subject,
                "html": html_body,
                "text": "",
                "status": "default",
                "allowed_variables": ALLOWED_VARIABLES,
            }
        )

    def put(self, request, purpose):
        if purpose not in EmailTemplate.Purpose.values:
            raise NotFound("Email template is unavailable.")
        serializer = EmailTemplateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        activate = data.pop("activate", False)
        platform = request.auth.platform
        with transaction.atomic():
            latest_version = (
                EmailTemplate.objects.filter(platform=platform, purpose=purpose)
                .order_by("-version")
                .values_list("version", flat=True)
                .first()
                or 0
            )
            if activate:
                EmailTemplate.objects.filter(
                    platform=platform, purpose=purpose, status="active"
                ).update(status="archived")
            template = EmailTemplate.objects.create(
                platform=platform,
                purpose=purpose,
                version=latest_version + 1,
                status="active" if activate else "draft",
                **data,
            )
            AuditEvent.objects.create(
                platform=platform,
                actor_type="platform",
                actor_id=request.auth.credential_id,
                action="email_template.saved",
                object_type="email_template",
                object_id=str(template.pk),
                details={"purpose": purpose, "version": template.version, "active": activate},
                request_id=getattr(request, "request_id", ""),
            )
        return Response(EmailTemplateSerializer(template).data, status=status.HTTP_201_CREATED)


class PlatformEmailTemplateTestView(APIView):
    permission_classes = [IsAuthenticated, PlatformScopePermission]
    scope_by_method = {"POST": "platform:templates:write"}

    def post(self, request, purpose):
        if purpose not in EmailTemplate.Purpose.values:
            raise NotFound("Email template is unavailable.")
        serializer = TemplateTestDeliverySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        platform = request.auth.platform
        template = (
            EmailTemplate.objects.filter(platform=platform, purpose=purpose, status="draft")
            .order_by("-version")
            .first()
        )
        if template is None:
            template = EmailTemplate.objects.filter(
                platform=platform, purpose=purpose, status="active"
            ).first()
        if template is None:
            subject, html_body = _default_template(purpose)
            template = EmailTemplate(purpose=purpose, subject=subject, html=html_body, text="")
        transaction.on_commit(
            lambda: send_templated_email(
                platform=platform,
                purpose=purpose,
                recipient=serializer.validated_data["recipient"],
                action_url="https://iam.invalid/email-template-preview",
                display_name="Preview User",
                tenant_name="Preview Tenant",
                template_override=template,
            )
        )
        return Response(status=status.HTTP_202_ACCEPTED)


class PlatformInvitationCollectionView(APIView):
    permission_classes = [IsAuthenticated, PlatformScopePermission]
    scope_by_method = {"GET": "platform:users:read", "POST": "platform:users:write"}

    def get(self, request, tenant_id):
        tenant = get_object_or_404(Tenant, pk=tenant_id, platform=request.auth.platform)
        invitations = Invitation.objects.filter(tenant=tenant).order_by("-created_at")
        return Response({"items": [self.serialize(item) for item in invitations]})

    def post(self, request, tenant_id):
        tenant = get_object_or_404(Tenant, pk=tenant_id, platform=request.auth.platform)
        if tenant.status != Tenant.Status.ACTIVE:
            raise ValidationError({"tenant_id": "Cannot invite users to an inactive tenant."})
        serializer = InvitationCreateSerializer(data=request.data, context={"tenant": tenant})
        serializer.is_valid(raise_exception=True)
        return_url = tenant.platform.settings.get("auth_action_redirect_uri", "")
        if return_url not in tenant.platform.settings.get("allowed_redirect_uris", []):
            raise ValidationError({"detail": "The platform email action URL is not configured."})
        token = secrets.token_urlsafe(32)
        try:
            with transaction.atomic():
                invitation = Invitation.objects.create(
                    platform=tenant.platform,
                    tenant=tenant,
                    email=serializer.validated_data["email"],
                    normalized_email=normalize_email(serializer.validated_data["email"]),
                    role_ids=[str(role.pk) for role in serializer.validated_data["roles"]],
                    token_hash=hashlib.sha256(token.encode()).hexdigest(),
                    return_url=return_url,
                    expires_at=timezone.now() + timedelta(days=7),
                    invited_by=request.auth.credential_id,
                )
                AuditEvent.objects.create(
                    platform=tenant.platform,
                    tenant=tenant,
                    actor_type="platform",
                    actor_id=request.auth.credential_id,
                    action="invitation.created",
                    object_type="invitation",
                    object_id=str(invitation.pk),
                    request_id=getattr(request, "request_id", ""),
                )
                action_url = append_action_params(
                    return_url,
                    {"action": "invite", "platform": tenant.platform.slug, "token": token},
                )
                transaction.on_commit(
                    lambda: send_templated_email(
                        platform=tenant.platform,
                        purpose=EmailTemplate.Purpose.INVITE,
                        recipient=invitation.email,
                        action_url=action_url,
                        display_name=invitation.email,
                        tenant_name=tenant.name,
                    )
                )
        except IntegrityError as exc:
            raise ValidationError("Could not create invitation; refresh and retry.") from exc
        return Response(self.serialize(invitation), status=status.HTTP_201_CREATED)

    @staticmethod
    def serialize(invitation):
        return {
            "id": str(invitation.pk),
            "tenant_id": str(invitation.tenant_id),
            "email": invitation.email,
            "role_ids": invitation.role_ids,
            "status": invitation.status,
            "expires_at": invitation.expires_at,
            "created_at": invitation.created_at,
        }


class InvitationResendView(APIView):
    permission_classes = [IsAuthenticated, PlatformScopePermission]
    scope_by_method = {"POST": "platform:users:write"}

    def post(self, request, invitation_id):
        invitation = get_object_or_404(
            Invitation.objects.select_related("platform", "tenant"),
            pk=invitation_id,
            platform=request.auth.platform,
        )
        if invitation.status != Invitation.Status.PENDING:
            raise NotFound("Invitation is unavailable.")
        token = secrets.token_urlsafe(32)
        with transaction.atomic():
            invitation.token_hash = hashlib.sha256(token.encode()).hexdigest()
            invitation.expires_at = timezone.now() + timedelta(days=7)
            invitation.save(update_fields=["token_hash", "expires_at"])
            action_url = append_action_params(
                invitation.return_url,
                {"action": "invite", "platform": invitation.platform.slug, "token": token},
            )
            transaction.on_commit(
                lambda: send_templated_email(
                    platform=invitation.platform,
                    purpose=EmailTemplate.Purpose.INVITE,
                    recipient=invitation.email,
                    action_url=action_url,
                    display_name=invitation.email,
                    tenant_name=invitation.tenant.name,
                )
            )
        return Response(self.serialize(invitation), status=status.HTTP_202_ACCEPTED)

    serialize = staticmethod(PlatformInvitationCollectionView.serialize)


class InvitationAcceptView(APIView):
    authentication_classes = [IAMAccessTokenAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = InvitationAcceptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        token_hash = hashlib.sha256(serializer.validated_data["token"].encode()).hexdigest()
        try:
            with transaction.atomic():
                invitation = (
                    Invitation.objects.select_for_update()
                    .select_related("tenant", "platform")
                    .get(
                        platform=request.user.platform,
                        token_hash=token_hash,
                        status=Invitation.Status.PENDING,
                        expires_at__gt=timezone.now(),
                    )
                )
                if invitation.normalized_email != request.user.normalized_email:
                    raise AuthenticationFailed("Invitation is invalid or expired.")
                membership = Membership.objects.filter(
                    platform=invitation.platform, tenant=invitation.tenant, user=request.user
                ).first()
                already_member = (
                    membership is not None and membership.status == Membership.Status.ACTIVE
                )
                membership_created = False
                if membership is None:
                    membership = Membership.objects.create(
                        platform=invitation.platform, tenant=invitation.tenant, user=request.user
                    )
                    membership_created = True
                elif membership.status != Membership.Status.ACTIVE:
                    raise AuthenticationFailed("Invitation is invalid or expired.")

                role_ids = invitation.role_ids
                roles = list(
                    Role.objects.filter(
                        pk__in=role_ids,
                        platform=invitation.platform,
                        tenant=invitation.tenant,
                        status="active",
                    )
                )
                if len(roles) != len(role_ids):
                    raise AuthenticationFailed("Invitation is invalid or expired.")

                existing_role_ids = [
                    str(role_id)
                    for role_id in TenantRoleAssignment.objects.filter(
                        membership=membership, role__status="active"
                    ).values_list("role_id", flat=True)
                ]
                combined_role_ids = list(dict.fromkeys([*existing_role_ids, *role_ids]))
                roles_changed = set(combined_role_ids) != set(existing_role_ids)
                if roles_changed:
                    replace_tenant_roles(
                        platform=invitation.platform,
                        tenant_id=invitation.tenant_id,
                        membership_id=membership.pk,
                        role_ids=combined_role_ids,
                    )

                invalidations = []
                if membership_created or roles_changed:
                    invalidations = record_authorization_change(
                        platform_id=invitation.platform_id,
                        user_ids=[request.user.pk],
                    )
                invitation.status = Invitation.Status.ACCEPTED
                invitation.accepted_by = request.user
                invitation.accepted_at = timezone.now()
                invitation.save(update_fields=["status", "accepted_by", "accepted_at"])
                AuditEvent.objects.create(
                    platform=invitation.platform,
                    tenant=invitation.tenant,
                    actor_type="user",
                    actor_id=str(request.user.pk),
                    action="invitation.accepted",
                    object_type="invitation",
                    object_id=str(invitation.pk),
                    request_id=getattr(request, "request_id", ""),
                )
        except Invitation.DoesNotExist as exc:
            raise AuthenticationFailed("Invitation is invalid or expired.") from exc
        return Response(
            {
                "already_member": already_member,
                "membership_id": str(membership.pk),
                "tenant_id": str(invitation.tenant_id),
                "authz_invalidations": invalidations,
            }
        )
