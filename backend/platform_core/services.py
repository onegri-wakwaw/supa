from contextlib import contextmanager

from django.core.exceptions import ValidationError
from django.db import connections, transaction
from django.utils import timezone

from .models import (
    EntitlementStatus,
    ModuleManifest,
    ModuleStatus,
    Tenant,
    TenantModuleEntitlement,
    TenantStatus,
)


@contextmanager
def _tenant_database_scope(tenant_id):
    """Temporarily bind a specific tenant inside the current transaction."""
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


@transaction.atomic
def mark_module_installed(*, module_key, actor):
    _require_platform_admin(actor)
    module = ModuleManifest.objects.select_for_update().get(key=module_key)
    if module.status != ModuleStatus.INSTALLED:
        module.status = ModuleStatus.INSTALLED
        module.installed_at = timezone.now()
        module.save(update_fields=("status", "installed_at", "updated_at"))
    return module


@transaction.atomic
def set_module_entitlement(*, tenant_id, module_key, enabled, actor):
    _require_platform_admin(actor)
    tenant = Tenant.objects.select_for_update().get(pk=tenant_id)
    module = ModuleManifest.objects.select_for_update().get(key=module_key)
    if tenant.status != TenantStatus.ACTIVE:
        raise ValidationError("Modules can only be enabled for active tenants.")
    if enabled and module.status != ModuleStatus.INSTALLED:
        raise ValidationError("Module must be installed before enabling.")

    with _tenant_database_scope(tenant.id):
        entitlement, _ = TenantModuleEntitlement.objects.get_or_create(tenant=tenant, module=module)
        entitlement.status = EntitlementStatus.ENABLED if enabled else EntitlementStatus.DISABLED
        entitlement.granted_at = timezone.now() if enabled else None
        entitlement.granted_by = actor if enabled else None
        entitlement.save(update_fields=("status", "granted_at", "granted_by", "updated_at"))
    return entitlement
