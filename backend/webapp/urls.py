from django.contrib.auth.views import LogoutView
from django.urls import path

from . import platform_views, views

app_name = "webapp"

urlpatterns = [
    path("login/", views.PortalLoginView.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("", views.dashboard, name="dashboard"),
    path("tenants/switch/", views.switch_tenant, name="switch-tenant"),
    path("tenants/clear/", views.clear_tenant, name="clear-tenant"),
    path("settings/", views.tenant_settings, name="tenant-settings"),
    path("platform/", platform_views.overview, name="platform-console"),
    path("platform/tenants/", platform_views.tenants_list, name="platform-tenants"),
    path("platform/tenants/new/", platform_views.tenant_new, name="platform-tenant-new"),
    path("platform/tenants/<uuid:tenant_id>/", platform_views.tenant_detail, name="platform-tenant-detail"),
    path("platform/tenants/<uuid:tenant_id>/approve/", platform_views.tenant_approve, name="platform-tenant-approve"),
    path("platform/tenants/<uuid:tenant_id>/transition/", platform_views.tenant_transition, name="platform-tenant-transition"),
]
