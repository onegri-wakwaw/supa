"""Platform-admin tenant management views.

This module deliberately contains tenant lifecycle administration only. Device,
enrollment, credential and IoT operations remain outside the web portal while
the IoT milestone is deferred.
"""
from functools import wraps

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from platform_core.authorization import is_platform_admin
from platform_core.models import (
    AuditEvent,
    RegistrationStatus,
    Tenant,
    TenantModuleEntitlement,
    TenantRegistrationApplication,
    TenantStatus,
)
from platform_core.registration.services import approve_registration, reject_registration
from platform_core.tenants.services import (
    approve_tenant,
    create_tenant,
    tenant_database_scope,
    transition_tenant_status,
)


def platform_admin_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect("webapp:login")
        if not is_platform_admin(request.user):
            return HttpResponseForbidden("Platform administrator permission is required.")
        return view(request, *args, **kwargs)
    return wrapped


def _tenants():
    return Tenant.objects.order_by("name")


def _paged(request, items, per_page=20):
    return Paginator(items, per_page).get_page(request.GET.get("page"))


def _tenant_audit(tenant, limit=30):
    with tenant_database_scope(tenant.id):
        return list(AuditEvent.objects.select_related("actor")[:limit])


@platform_admin_required
def overview(request):
    tenants = list(_tenants())
    totals = {"total": len(tenants), "active": 0, "pending": 0, "suspended": 0, "closed": 0}
    for tenant in tenants:
        totals[tenant.status] = totals.get(tenant.status, 0) + 1
    recent_audit = []
    for tenant in tenants:
        recent_audit.extend(_tenant_audit(tenant, 12))
    recent_audit.sort(key=lambda event: event.occurred_at, reverse=True)
    pending_registrations = TenantRegistrationApplication.objects.filter(
        status=RegistrationStatus.PENDING_REVIEW
    ).count()
    return render(request, "webapp/platform/overview.html", {
        "tenant_totals": totals,
        "recent_tenants": tenants[:8],
        "recent_audit": recent_audit[:12],
        "pending_registrations": pending_registrations,
    })


@platform_admin_required
def tenants_list(request):
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "").strip()
    tenants = _tenants()
    if query:
        tenants = tenants.filter(Q(name__icontains=query) | Q(slug__icontains=query))
    if status in TenantStatus.values:
        tenants = tenants.filter(status=status)
    return render(request, "webapp/platform/tenants.html", {
        "page_obj": _paged(request, list(tenants)),
        "query": query,
        "status": status,
        "status_choices": TenantStatus.choices,
    })


@platform_admin_required
def tenant_new(request):
    if request.method == "POST":
        try:
            tenant = create_tenant(
                actor=request.user,
                name=request.POST.get("name", ""),
                slug=request.POST.get("slug", ""),
            )
        except ValidationError as error:
            for message in error.messages:
                messages.error(request, message)
        else:
            messages.success(request, f"Tenant '{tenant.name}' dibuat dengan status pending.")
            return redirect("webapp:platform-tenant-detail", tenant_id=tenant.id)
    return render(request, "webapp/platform/tenant_form.html")


@platform_admin_required
def tenant_detail(request, tenant_id):
    tenant = _tenants().filter(pk=tenant_id).first()
    if tenant is None:
        return HttpResponseForbidden("Tenant is unavailable.")
    with tenant_database_scope(tenant.id):
        entitlements = list(
            TenantModuleEntitlement.objects.filter(tenant=tenant)
            .select_related("module").order_by("module__key")
        )
    return render(request, "webapp/platform/tenant_detail.html", {
        "tenant": tenant,
        "entitlements": entitlements,
        "audit_events": _tenant_audit(tenant),
    })


@require_POST
@platform_admin_required
def tenant_approve(request, tenant_id):
    try:
        approve_tenant(tenant_id=tenant_id, actor=request.user)
        messages.success(request, "Tenant diaktifkan.")
    except (Tenant.DoesNotExist, ValidationError) as error:
        messages.error(request, str(error))
    return redirect("webapp:platform-tenant-detail", tenant_id=tenant_id)


@require_POST
@platform_admin_required
def tenant_transition(request, tenant_id):
    target = (request.POST.get("target") or "").strip()
    try:
        transition_tenant_status(
            actor=request.user, tenant_id=tenant_id, target_status=target
        )
        messages.success(request, f"Status tenant diubah menjadi {target}.")
    except (Tenant.DoesNotExist, ValidationError) as error:
        messages.error(request, str(error))
    return redirect("webapp:platform-tenant-detail", tenant_id=tenant_id)


@platform_admin_required
def registrations_list(request):
    applications = (
        TenantRegistrationApplication.objects
        .select_related("applicant", "tenant", "reviewed_by")
        .prefetch_related("events")
        .order_by("-created_at")
    )
    return render(request, "webapp/platform/registrations.html", {
        "page_obj": _paged(request, applications, per_page=20),
    })


@require_POST
@platform_admin_required
def registration_approve(request, application_id):
    try:
        application = approve_registration(
            application_id=application_id, actor=request.user, request=request
        )
        messages.success(
            request,
            f"Permohonan {application.business_name} disetujui. "
            "Tenant dibuat dalam status pending dan belum dapat diakses.",
        )
    except (TenantRegistrationApplication.DoesNotExist, ValidationError, PermissionError) as error:
        messages.error(request, str(error))
    return redirect("webapp:platform-registrations")


@require_POST
@platform_admin_required
def registration_reject(request, application_id):
    try:
        reject_registration(
            application_id=application_id,
            actor=request.user,
            reason=request.POST.get("reason", ""),
            request=request,
        )
        messages.success(request, "Permohonan ditolak dan keputusan dicatat.")
    except (TenantRegistrationApplication.DoesNotExist, ValidationError, PermissionError) as error:
        messages.error(request, str(error))
    return redirect("webapp:platform-registrations")
