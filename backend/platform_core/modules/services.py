from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from ..models import (
    EntitlementStatus, ModuleManifest, ModuleStatus, Tenant, TenantModuleEntitlement, TenantStatus,
)
from ..tenants.services import _require_platform_admin, tenant_database_scope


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
    with tenant_database_scope(tenant.id):
        entitlement, _ = TenantModuleEntitlement.objects.get_or_create(tenant=tenant, module=module)
        entitlement.status = EntitlementStatus.ENABLED if enabled else EntitlementStatus.DISABLED
        entitlement.granted_at = timezone.now() if enabled else None
        entitlement.granted_by = actor if enabled else None
        entitlement.save(update_fields=("status", "granted_at", "granted_by", "updated_at"))
    return entitlement
