"""Compatibility facade for platform administration services."""
from .modules.services import mark_module_installed, set_module_entitlement
from .tenants.services import approve_tenant

__all__ = ["approve_tenant", "mark_module_installed", "set_module_entitlement"]
