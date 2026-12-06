"""Compatibility imports; implementation lives in the modules domain."""
from .modules.platform_api import (
    PlatformModuleInstallView,
    PlatformModulesView,
    PlatformTenantApprovalView,
    PlatformTenantEntitlementView,
    PlatformTenantsView,
)

__all__ = [
    "PlatformModuleInstallView",
    "PlatformModulesView",
    "PlatformTenantApprovalView",
    "PlatformTenantEntitlementView",
    "PlatformTenantsView",
]
