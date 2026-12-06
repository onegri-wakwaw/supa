from contextlib import contextmanager

from django.core.exceptions import ValidationError
from django.db import connections, transaction

from ..models import Tenant, TenantStatus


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


@transaction.atomic
def approve_tenant(*, tenant_id, actor):
    _require_platform_admin(actor)
    tenant = Tenant.objects.select_for_update().get(pk=tenant_id)
    if tenant.status not in (TenantStatus.PENDING, TenantStatus.SUSPENDED):
        raise ValidationError("Only pending or suspended tenants can be activated.")
    tenant.status = TenantStatus.ACTIVE
    tenant.save(update_fields=("status", "updated_at"))
    return tenant
