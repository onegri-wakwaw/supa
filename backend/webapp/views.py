from contextlib import contextmanager

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.db import connections
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.urls import NoReverseMatch, reverse
from django.views.decorators.http import require_POST

from platform_core.authorization import is_platform_admin
from platform_core.models import (
    Membership,
    MembershipStatus,
    ModuleManifest,
    Tenant,
    TenantStatus,
)

from .forms import SUPALoginForm


class PortalLoginView(LoginView):
    """Login view that sends platform administrators to the Platform Admin Portal."""

    authentication_form = SUPALoginForm
    template_name = "webapp/login.html"

    def get_success_url(self):
        redirect_to = self.get_redirect_url()
        if redirect_to:
            return redirect_to
        if is_platform_admin(self.request.user):
            return reverse("webapp:platform-console")
        return super().get_success_url()


@contextmanager
def _own_membership_scope():
    """Use the RLS own-membership read path while listing tenant choices."""
    connection = connections["default"]
    if connection.vendor != "postgresql":
        yield
        return
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_setting('app.tenant_id', true)")
        previous = cursor.fetchone()[0] or ""
        cursor.execute("SELECT set_config('app.tenant_id', '', true)")
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('app.tenant_id', %s, true)", [previous])


def home(request):
    if request.user.is_authenticated:
        if is_platform_admin(request.user):
            return redirect("webapp:platform-console")
        if request.tenant is None:
            return redirect("webapp:switch-tenant")
        return redirect("webapp:dashboard")
    return render(request, "webapp/landing.html")


@login_required
def dashboard(request):
    if request.tenant is None:
        return redirect("webapp:switch-tenant")
    return render(request, "webapp/dashboard.html")


@login_required
def switch_tenant(request):
    if request.method == "POST":
        slug = request.POST.get("tenant", "").strip()
        tenant = Tenant.objects.filter(slug=slug, status=TenantStatus.ACTIVE).first()
        allowed = bool(tenant and is_platform_admin(request.user))
        if tenant and not allowed:
            with _own_membership_scope():
                allowed = Membership.objects.filter(
                    user=request.user,
                    tenant=tenant,
                    status=MembershipStatus.ACTIVE,
                ).exists()
        if not allowed:
            messages.error(request, "Tenant tidak tersedia atau akun Anda tidak memiliki akses aktif.")
        else:
            request.session["supa_tenant_slug"] = tenant.slug
            messages.success(request, f"Workspace {tenant.name} berhasil dipilih.")
            return redirect("webapp:dashboard")

    if is_platform_admin(request.user):
        tenants = Tenant.objects.filter(status=TenantStatus.ACTIVE).order_by("name")
    else:
        with _own_membership_scope():
            memberships = (
                Membership.objects.filter(
                    user=request.user,
                    status=MembershipStatus.ACTIVE,
                    tenant__status=TenantStatus.ACTIVE,
                )
                .select_related("tenant")
                .order_by("tenant__name")
            )
            tenants = [membership.tenant for membership in memberships]
    return render(request, "webapp/tenant_switch.html", {"tenant_choices": tenants})


@login_required
@require_POST
def clear_tenant(request):
    request.session.pop("supa_tenant_slug", None)
    messages.info(request, "Workspace telah dilepas.")
    return redirect("webapp:switch-tenant")


@login_required
def tenant_settings(request):
    if request.tenant is None:
        return redirect("webapp:switch-tenant")
    settings_modules = []
    for entitlement in request.enabled_modules:
        module = getattr(entitlement, "module", None)
        manifest = getattr(module, "manifest", None)
        if not isinstance(manifest, dict):
            continue
        entries = manifest.get("settings", [])
        if not isinstance(entries, list):
            continue
        valid_entries = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            label = entry.get("label")
            if not isinstance(label, str) or not label.strip():
                continue
            allowed_roles = entry.get("roles", ["tenant_admin"])
            if not isinstance(allowed_roles, list) or any(
                not isinstance(role, str) for role in allowed_roles
            ):
                continue
            if allowed_roles and (
                request.active_membership is None
                or request.active_membership.role not in allowed_roles
            ) and not request.is_platform_admin:
                continue
            url_name = entry.get("url_name")
            try:
                url = reverse(url_name) if isinstance(url_name, str) and url_name else None
            except NoReverseMatch:
                url = None
            valid_entries.append(
                {
                    "label": label.strip(),
                    "description": str(entry.get("description", "")),
                    "url": url,
                }
            )
        if valid_entries:
            settings_modules.append({"module": module, "entries": valid_entries})
    return render(
        request,
        "webapp/tenant_settings.html",
        {"settings_modules": settings_modules},
    )


@login_required
def platform_console(request):
    if not is_platform_admin(request.user):
        return HttpResponseForbidden("Platform administrator permission is required.")
    tenants = Tenant.objects.order_by("-created_at")[:10]
    catalog = [
        {"module": module}
        for module in ModuleManifest.objects.order_by("key")
    ]
    return render(
        request,
        "webapp/platform_console.html",
        {"recent_tenants": tenants, "module_catalog": catalog},
    )
