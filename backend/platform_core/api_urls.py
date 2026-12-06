from django.urls import include, path

from .api import (
    MeView,
    MyTenantsView,
    PushDeviceRegistrationView,
    TenantModulesView,
)
from .platform_api import (
    PlatformModuleInstallView,
    PlatformModulesView,
    PlatformTenantApprovalView,
    PlatformTenantEntitlementView,
    PlatformTenantsView,
)

urlpatterns = [
    path("", include("platform_core.devices.api_urls")),
    path("me/", MeView.as_view(), name="me"),
    path("tenants/", MyTenantsView.as_view(), name="my-tenants"),
    path("tenant/modules/", TenantModulesView.as_view(), name="tenant-modules"),
    path("devices/push-token/", PushDeviceRegistrationView.as_view(), name="push-device-registration"),
    path("platform/tenants/", PlatformTenantsView.as_view(), name="platform-tenants"),
    path("platform/tenants/<uuid:tenant_id>/approve/", PlatformTenantApprovalView.as_view(), name="platform-tenant-approve"),
    path("platform/tenants/<uuid:tenant_id>/modules/<slug:module_key>/", PlatformTenantEntitlementView.as_view(), name="platform-tenant-entitlement"),
    path("platform/modules/", PlatformModulesView.as_view(), name="platform-modules"),
    path("platform/modules/<slug:module_key>/install/", PlatformModuleInstallView.as_view(), name="platform-module-install"),
]
