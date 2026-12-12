from django.contrib.auth.views import LogoutView
from django.urls import path

from . import platform_views, registration_views, views

app_name = "webapp"

urlpatterns = [
    path("login/", views.PortalLoginView.as_view(), name="login"),
    path("register/", registration_views.register, name="register"),
    path("register/verify/<uuid:application_id>/<str:token>/", registration_views.verify_registration, name="registration-verify"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("", views.dashboard, name="dashboard"),
    path("tenants/switch/", views.switch_tenant, name="switch-tenant"),
    path("tenants/clear/", views.clear_tenant, name="clear-tenant"),
    path("settings/", views.tenant_settings, name="tenant-settings"),
    # Platform Admin Portal
    path("platform/", platform_views.overview, name="platform-console"),
    path("platform/tenants/", platform_views.tenants_list, name="platform-tenants"),
    path("platform/registrations/", platform_views.registrations_list, name="platform-registrations"),
    path("platform/registrations/<uuid:application_id>/approve/", platform_views.registration_approve, name="platform-registration-approve"),
    path("platform/registrations/<uuid:application_id>/reject/", platform_views.registration_reject, name="platform-registration-reject"),
    path("platform/tenants/new/", platform_views.tenant_new, name="platform-tenant-new"),
    path("platform/tenants/<uuid:tenant_id>/", platform_views.tenant_detail, name="platform-tenant-detail"),
    path("platform/tenants/<uuid:tenant_id>/approve/", platform_views.tenant_approve, name="platform-tenant-approve"),
    path("platform/tenants/<uuid:tenant_id>/transition/", platform_views.tenant_transition, name="platform-tenant-transition"),
    path("platform/devices/", platform_views.devices_list, name="platform-devices"),
    path("platform/devices/new/", platform_views.device_new, name="platform-device-new"),
    path("platform/devices/<uuid:device_id>/", platform_views.device_detail, name="platform-device-detail"),
    path("platform/devices/<uuid:device_id>/lifecycle/", platform_views.device_lifecycle, name="platform-device-lifecycle"),
    path("platform/devices/<uuid:device_id>/release/", platform_views.device_release, name="platform-device-release"),
    path("platform/devices/<uuid:device_id>/reassign/", platform_views.device_reassign, name="platform-device-reassign"),
    path("platform/enrollment/", platform_views.enrollment_list, name="platform-enrollment"),
    path("platform/enrollment/authorize/", platform_views.enrollment_create, name="platform-enrollment-create"),
    path("platform/credentials/", platform_views.credentials_list, name="platform-credentials"),
    path(
        "platform/credentials/<uuid:device_id>/<uuid:credential_id>/revoke/",
        platform_views.credential_revoke,
        name="platform-credential-revoke",
    ),
    path("platform/audit/", platform_views.audit_list, name="platform-audit"),
]