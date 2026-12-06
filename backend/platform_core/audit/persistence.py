from django.core.exceptions import ValidationError
from django.db import transaction

from ..models import AuditEvent


@transaction.atomic
def record_audit_event(
    *, action, actor=None, tenant, resource_type="", resource_id="", metadata=None,
    correlation_id=None, ip_address=None, user_agent=""
):
    """Append a tenant-scoped security/business audit event in the caller's transaction."""
    if tenant is None:
        raise ValidationError("Audit events must be assigned to a tenant.")
    return AuditEvent.objects.create(
        action=action,
        actor=actor,
        tenant=tenant,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id else "",
        metadata=metadata or {},
        correlation_id=correlation_id,
        ip_address=ip_address,
        user_agent=user_agent or "",
    )
