from apps.audit.models import AuditEvent


def record_platform_event(*, request, action, object_type, object_id, tenant=None, details=None):
    credential = request.auth
    AuditEvent.objects.create(
        platform=credential.platform,
        tenant=tenant,
        actor_type="platform_credential",
        actor_id=credential.credential_id,
        action=action,
        object_type=object_type,
        object_id=str(object_id),
        request_id=getattr(request, "request_id", ""),
        details=details or {},
    )
