"""Compatibility imports; implementation lives in the tenants domain."""
from .tenants.middleware import TenantContextMiddleware

__all__ = ["TenantContextMiddleware"]
