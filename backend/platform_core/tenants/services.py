import re
from contextlib import contextmanager

from django.core.exceptions import ValidationError
from django.db import connections, transaction

from ..audit.persistence import record_audit_event
from ..models import Membership, MembershipStatus, Tenant, TenantStatus

_SLUG_PATTERN = re.compile(r"\A[a-z0-9](?:[a-z0-9-]{0,78}[a-z0-9])?\Z")
_TENANT_TRANSITIONS = {
    TenantStatus.PENDING: {TenantStatus.ACTIVE},
    TenantStatus.ACTIVE: {TenantStatus.SUSPENDED, TenantStatus.CLOSED},
    TenantStatus.SUSPENDED: {TenantStatus.ACTIVE, TenantStatus.CLOSED},
    TenantStatus.CLOSED: set(),
}


@contextmanager
def tenant_database_scope(tenant_id):
    """Temporarily bind a tenant inside the current transaction."""
    if connections["default"].vendor != "postgresql":
        yield
        return
    with connections["default"].cursor() as cursor:
        cursor.execute("SELECT current_setting('app.tenant_id', true)")
        previous_tenant_id = cursor.fetchone()[0] or ""
        cursor.execute("SELECT set_config('app.tenant_id', %s, true)", [str(tenant_id)])
    try:
        yield
    finally:
        with connections["default"].cursor() as cursor:
            cursor.execute("SELECT set_config('app.tenant_id', %s, true)", [previous_tenant_id])


def _require_platform_admin(actor):
    if not actor.is_superuser and not actor.platform_roles.filter(role="platform_admin").exists():
        raise PermissionError("Only a platform administrator may perform this operation.")


def _activate_registration_memberships(tenant):
    """Activate only the applicant membership created by registration approval."""
    Membership.objects.filter(
        tenant=tenant,
        user__tenant_application__tenant=tenant,
        status=MembershipStatus.INVITED,
    ).update(status=MembershipStatus.ACTIVE)


@transaction.atomic
def approve_tenant(*, tenant_id, actor):
    _require_platform_admin(actor)
    tenant = Tenant.objects.select_for_update().get(pk=tenant_id)
    if tenant.status not in (TenantStatus.PENDING, TenantStatus.SUSPENDED):
        raise ValidationError("Only pending or suspended tenants can be activated.")
    previous = tenant.status
    tenant.status = TenantStatus.ACTIVE
    tenant.save(update_fields=("status", "updated_at"))
    with tenant_database_scope(tenant.id):
        _activate_registration_memberships(tenant)
        record_audit_event(
            action="tenant.activated",
            actor=actor,
            tenant=tenant,
            resource_type="tenant",
            resource_id=tenant.id,
            metadata={"from_status": previous, "to_status": TenantStatus.ACTIVE},
        )
    return tenant


@transaction.atomic
def create_tenant(*, actor, name, slug):
    """Create a PENDING tenant through the platform service; approval is separate."""
    _require_platform_admin(actor)
    name = str(name or "").strip()
    slug = str(slug or "").strip().lower()
    if not name or len(name) > 180:
        raise ValidationError("A tenant name of 1-180 characters is required.")
    if not _SLUG_PATTERN.fullmatch(slug):
        raise ValidationError("Slug must be 1-80 lowercase letters, digits, or hyphens.")
    if Tenant.objects.filter(slug=slug).exists():
        raise ValidationError("That slug is already in use.")
    tenant = Tenant.objects.create(name=name, slug=slug, status=TenantStatus.PENDING)
    with tenant_database_scope(tenant.id):
        record_audit_event(
            action="tenant.created",
            actor=actor,
            tenant=tenant,
            resource_type="tenant",
            resource_id=tenant.id,
            metadata={"slug": tenant.slug},
        )
    return tenant


@transaction.atomic
def transition_tenant_status(*, actor, tenant_id, target_status):
    """Apply a permitted tenant lifecycle transition with an audit record."""
    _require_platform_admin(actor)
    try:
        target = TenantStatus(str(target_status))
    except ValueError as exc:
        raise ValidationError("Unsupported tenant status.") from exc
    tenant = Tenant.objects.select_for_update().get(pk=tenant_id)
    if target not in _TENANT_TRANSITIONS[tenant.status]:
        raise ValidationError(f"Transition from {tenant.status} to {target} is not allowed.")
    previous = tenant.status
    tenant.status = target
    tenant.save(update_fields=("status", "updated_at"))
    with tenant_database_scope(tenant.id):
        if target == TenantStatus.ACTIVE:
            _activate_registration_memberships(tenant)
        record_audit_event(
            action=f"tenant.{target}",
            actor=actor,
            tenant=tenant,
            resource_type="tenant",
            resource_id=tenant.id,
            metadata={"from_status": previous, "to_status": target},
        )
    return tenant
