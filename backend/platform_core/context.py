"""Compatibility imports; implementation lives in the tenants domain."""
from .tenants.context import get_current_tenant_id, reset_current_tenant_id, set_current_tenant_id

__all__ = ["get_current_tenant_id", "reset_current_tenant_id", "set_current_tenant_id"]
