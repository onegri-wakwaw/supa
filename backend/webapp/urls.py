from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

app_name = "webapp"

urlpatterns = [
    path("login/", auth_views.LoginView.as_view(template_name="webapp/login.html"), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("", views.dashboard, name="dashboard"),
    path("tenants/switch/", views.switch_tenant, name="switch-tenant"),
    path("tenants/clear/", views.clear_tenant, name="clear-tenant"),
    path("settings/", views.tenant_settings, name="tenant-settings"),
    path("platform/", views.platform_console, name="platform-console"),
]
