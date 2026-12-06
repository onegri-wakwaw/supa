from django.db import models
from .identity import User
from .tenants import Tenant

class ModuleStatus(models.TextChoices):
    AVAILABLE = "available", "Available"
    INSTALLED = "installed", "Installed"

class ModuleManifest(models.Model):
    key = models.SlugField(max_length=80, unique=True)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    version = models.CharField(max_length=40)
    minimum_platform_version = models.CharField(max_length=40, blank=True)
    status = models.CharField(max_length=20, choices=ModuleStatus.choices, default=ModuleStatus.AVAILABLE)
    manifest = models.JSONField(default=dict)
    installed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("key",)

class EntitlementStatus(models.TextChoices):
    ENABLED = "enabled", "Enabled"
    DISABLED = "disabled", "Disabled"
    SUSPENDED = "suspended", "Suspended"

class TenantModuleEntitlement(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="module_entitlements")
    module = models.ForeignKey(ModuleManifest, on_delete=models.PROTECT, related_name="tenant_entitlements")
    status = models.CharField(max_length=20, choices=EntitlementStatus.choices, default=EntitlementStatus.DISABLED)
    granted_at = models.DateTimeField(null=True, blank=True)
    granted_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("tenant", "module"), name="uq_tenant_module_entitlement")]
        indexes = [models.Index(fields=("tenant", "status"), name="ix_entitlement_tenant_status")]

class TenantOwnedModel(models.Model):
    """Base class for business records that must be isolated by tenant."""

    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True

