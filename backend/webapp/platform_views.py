"""Server-rendered Platform Admin Portal.

All reads of tenant-owned rows happen inside ``tenant_database_scope`` because the
device/credential/intent/audit tables are FORCE ROW LEVEL SECURITY. All writes go
through the existing platform service layer; nothing here is raw SQL.
"""
from __future__ import annotations

import uuid
from functools import wraps

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from platform_core.authorization import is_platform_admin
from platform_core.devices.credentials import revoke_device_credential
from platform_core.devices.enrollment import create_enrollment_authorization
from platform_core.devices.services import (
    _LIFECYCLE_TRANSITIONS,
    device_row_scope,
    reassign_device,
    register_device,
    release_device_assignment,
    transition_device_lifecycle,
)
from platform_core.models import (
    AuditEvent,
    Device,
    DeviceAssignment,
    DeviceAssignmentStatus,
    DeviceCredential,
    DeviceCredentialStatus,
    DeviceEnrollmentAuthorization,
    DeviceIssuanceIntent,
    DeviceLifecycleStatus,
    DeviceStatus,
    EnrollmentIntentStatus,
    Tenant,
    TenantModuleEntitlement,
    TenantStatus,
    TenantRegistrationApplication,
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


def _paged(request, items, per_page=20):
    paginator = Paginator(items, per_page)
    return paginator.get_page(request.GET.get("page"))


def _tenants():
    return Tenant.objects.order_by("name")


def _locate_device(device_id):
    """Find the active assignment/tenant for a platform device across tenants."""
    for tenant in _tenants():
        with tenant_database_scope(tenant.id):
            assignment = (
                DeviceAssignment.objects.filter(
                    device_id=device_id, status=DeviceAssignmentStatus.ACTIVE
                )
                .select_related("tenant")
                .first()
            )
            if assignment is not None:
                return tenant, assignment
    return None, None


def _registry_devices():
    """List devices with an active assignment, scoped per tenant for RLS."""
    records = []
    for tenant in _tenants():
        with tenant_database_scope(tenant.id):
            devices = (
                Device.objects.filter(
                    assignments__tenant=tenant,
                    assignments__status=DeviceAssignmentStatus.ACTIVE,
                )
                .distinct()
                .select_related("status")
                .order_by("device_identifier")
            )
            for device in devices:
                records.append({"device": device, "tenant": tenant})
    return records


def _tenant_counts(tenant):
    with tenant_database_scope(tenant.id):
        return {
            "devices": Device.objects.count(),
            "credentials_pending": DeviceCredential.objects.filter(
                status=DeviceCredentialStatus.PENDING
            ).count(),
            "credentials_active": DeviceCredential.objects.filter(
                status=DeviceCredentialStatus.ACTIVE
            ).count(),
            "intents_open": DeviceIssuanceIntent.objects.exclude(
                status__in=[
                    EnrollmentIntentStatus.BOUND,
                    EnrollmentIntentStatus.REVOKED,
                    EnrollmentIntentStatus.REJECTED,
                ]
            ).count(),
        }


def _recent_audit(limit=12, tenant_id=None):
    events = []
    for tenant in _tenants():
        if tenant_id and str(tenant.id) != str(tenant_id):
            continue
        with tenant_database_scope(tenant.id):
            events.extend(
                AuditEvent.objects.select_related("actor", "tenant")[:50]
            )
    events.sort(key=lambda event: event.occurred_at, reverse=True)
    return events[:limit]


@platform_admin_required
def overview(request):
    tenants = list(_tenants())
    totals = {"total": len(tenants), "active": 0, "pending": 0, "suspended": 0, "closed": 0}
    devices = credentials_pending = credentials_active = intents_open = 0
    for tenant in tenants:
        totals[tenant.status] = totals.get(tenant.status, 0) + 1
        counts = _tenant_counts(tenant)
        devices += counts["devices"]
        credentials_pending += counts["credentials_pending"]
        credentials_active += counts["credentials_active"]
        intents_open += counts["intents_open"]
    return render(
        request,
        "webapp/platform/overview.html",
        {
            "tenant_totals": totals,
            "device_total": devices,
            "credentials_pending": credentials_pending,
            "credentials_active": credentials_active,
            "intents_open": intents_open,
            "recent_tenants": tenants[:8],
            "recent_audit": _recent_audit(12),
        },
    )


@platform_admin_required
def tenants_list(request):
    query = request.GET.get("q", "").strip()
    status = request.GET.get("status", "").strip()
    tenants = _tenants()
    if query:
        tenants = tenants.filter(Q(name__icontains=query) | Q(slug__icontains=query))
    if status in TenantStatus.values:
        tenants = tenants.filter(status=status)
    page = _paged(request, list(tenants))
    return render(
        request,
        "webapp/platform/tenants.html",
        {
            "page_obj": page,
            "query": query,
            "status": status,
            "status_choices": TenantStatus.choices,
        },
    )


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
        devices = list(
            Device.objects.filter(
                assignments__tenant=tenant, assignments__status=DeviceAssignmentStatus.ACTIVE
            )
            .distinct()
            .order_by("device_identifier")
        )
        entitlements = list(
            TenantModuleEntitlement.objects.filter(tenant=tenant)
            .select_related("module")
            .order_by("module__key")
        )
        audit = list(AuditEvent.objects.select_related("actor")[:30])
    return render(
        request,
        "webapp/platform/tenant_detail.html",
        {
            "tenant": tenant,
            "devices": devices,
            "entitlements": entitlements,
            "audit_events": audit,
            "counts": _tenant_counts(tenant),
        },
    )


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
        transition_tenant_status(actor=request.user, tenant_id=tenant_id, target_status=target)
        messages.success(request, f"Status tenant diubah menjadi {target}.")
    except (Tenant.DoesNotExist, ValidationError) as error:
        messages.error(request, str(error))
    return redirect("webapp:platform-tenant-detail", tenant_id=tenant_id)



@platform_admin_required
def registrations_list(request):
    applications = TenantRegistrationApplication.objects.select_related(
        "applicant", "tenant", "reviewed_by"
    ).prefetch_related("events").order_by("-created_at")
    return render(request, "webapp/platform/registrations.html", {"applications": applications})


@require_POST
@platform_admin_required
def registration_approve(request, application_id):
    try:
        approve_registration(application_id=application_id, actor=request.user, request=request)
        messages.success(request, "Permohonan disetujui. Tenant pending; workspace belum dapat diakses.")
    except (TenantRegistrationApplication.DoesNotExist, ValidationError, PermissionError) as error:
        messages.error(request, str(error))
    return redirect("webapp:platform-registrations")


@require_POST
@platform_admin_required
def registration_reject(request, application_id):
    try:
        reject_registration(application_id=application_id, actor=request.user, reason=request.POST.get("reason", ""), request=request)
        messages.success(request, "Permohonan ditolak dan keputusan dicatat.")
    except (TenantRegistrationApplication.DoesNotExist, ValidationError, PermissionError) as error:
        messages.error(request, str(error))
    return redirect("webapp:platform-registrations")


@platform_admin_required
def devices_list(request):
    query = request.GET.get("q", "").strip().lower()
    records = _registry_devices()
    if query:
        records = [
            item
            for item in records
            if query in item["device"].device_identifier.lower()
            or query in item["device"].device_type.lower()
            or query in item["tenant"].name.lower()
        ]
    page = _paged(request, records)
    return render(
        request,
        "webapp/platform/devices.html",
        {"page_obj": page, "query": request.GET.get("q", "")},
    )


@platform_admin_required
def device_new(request):
    active_tenants = _tenants().filter(status=TenantStatus.ACTIVE)
    if request.method == "POST":
        tenant = active_tenants.filter(pk=request.POST.get("tenant_id")).first()
        if tenant is None:
            messages.error(request, "Tenant aktif tidak ditemukan.")
        else:
            try:
                device = register_device(
                    actor=request.user,
                    tenant=tenant,
                    device_identifier=request.POST.get("device_identifier", ""),
                    device_type=request.POST.get("device_type", ""),
                    manufacturer=request.POST.get("manufacturer", ""),
                    model=request.POST.get("model", ""),
                    serial_number=request.POST.get("serial_number", ""),
                )
            except ValidationError as error:
                for message in error.messages:
                    messages.error(request, message)
            else:
                messages.success(request, "Device terdaftar dan di-assign ke tenant.")
                return redirect("webapp:platform-device-detail", device_id=device.id)
    return render(
        request, "webapp/platform/device_form.html", {"active_tenants": active_tenants}
    )


@platform_admin_required
def device_detail(request, device_id):
    tenant, _assignment = _locate_device(device_id)
    if tenant is None:
        return HttpResponseForbidden("Device is unavailable.")
    with tenant_database_scope(tenant.id), device_row_scope(device_id):
        device = Device.objects.select_related("status").filter(pk=device_id).first()
        if device is None:
            return HttpResponseForbidden("Device is unavailable.")
        device_status = DeviceStatus.objects.filter(device=device).first()
        credentials = list(
            DeviceCredential.objects.filter(device=device).order_by("-created_at")
        )
        intents = list(
            DeviceIssuanceIntent.objects.filter(device=device).order_by("-created_at")[:20]
        )
        assignments = list(
            DeviceAssignment.objects.filter(device=device).select_related("tenant").order_by("-assigned_at")
        )
        capabilities = list(device.capabilities.all().order_by("capability_code"))
        allowed_transitions = sorted(
            str(status) for status in _LIFECYCLE_TRANSITIONS.get(device.lifecycle_status, set())
        )
    return render(
        request,
        "webapp/platform/device_detail.html",
        {
            "device": device,
            "device_status": device_status,
            "tenant": tenant,
            "credentials": credentials,
            "intents": intents,
            "assignments": assignments,
            "capabilities": capabilities,
            "allowed_transitions": allowed_transitions,
            "all_tenants": _tenants().filter(status=TenantStatus.ACTIVE),
        },
    )


@require_POST
@platform_admin_required
def device_lifecycle(request, device_id):
    tenant = _tenants().filter(pk=request.POST.get("tenant_id")).first()
    if tenant is None:
        messages.error(request, "Tenant tidak ditemukan.")
        return redirect("webapp:platform-device-detail", device_id=device_id)
    try:
        transition_device_lifecycle(
            actor=request.user,
            tenant=tenant,
            device_id=device_id,
            target_status=request.POST.get("target_status", ""),
        )
        messages.success(request, "Lifecycle device diperbarui.")
    except (Device.DoesNotExist, ValidationError) as error:
        messages.error(request, str(error))
    return redirect("webapp:platform-device-detail", device_id=device_id)


@require_POST
@platform_admin_required
def device_release(request, device_id):
    tenant = _tenants().filter(pk=request.POST.get("tenant_id")).first()
    if tenant is None:
        messages.error(request, "Tenant tidak ditemukan.")
        return redirect("webapp:platform-device-detail", device_id=device_id)
    try:
        release_device_assignment(actor=request.user, tenant=tenant, device_id=device_id)
        messages.success(request, "Assignment device dilepas (reprovisioning dipaksa).")
    except (Device.DoesNotExist, ValidationError) as error:
        messages.error(request, str(error))
    return redirect("webapp:platform-device-detail", device_id=device_id)


@require_POST
@platform_admin_required
def device_reassign(request, device_id):
    previous = _tenants().filter(pk=request.POST.get("previous_tenant_id")).first()
    new = _tenants().filter(pk=request.POST.get("new_tenant_id")).first()
    if previous is None or new is None:
        messages.error(request, "Tenant sumber/tujuan tidak valid.")
        return redirect("webapp:platform-device-detail", device_id=device_id)
    try:
        reassign_device(
            actor=request.user,
            device_id=device_id,
            previous_tenant_id=previous.id,
            new_tenant_id=new.id,
        )
        messages.success(request, "Device di-reassign ke tenant baru.")
    except (Device.DoesNotExist, ValidationError) as error:
        messages.error(request, str(error))
    return redirect("webapp:platform-device-detail", device_id=device_id)


@platform_admin_required
def enrollment_list(request):
    intents = []
    authorizations = []
    eligible = []
    for tenant in _tenants():
        with tenant_database_scope(tenant.id):
            for intent in (
                DeviceIssuanceIntent.objects.filter(tenant=tenant)
                .select_related("device")
                .order_by("-created_at")[:50]
            ):
                intents.append({"tenant": tenant, "intent": intent})
            for auth in (
                DeviceEnrollmentAuthorization.objects.filter(tenant=tenant)
                .select_related("device")
                .order_by("-created_at")[:50]
            ):
                authorizations.append({"tenant": tenant, "auth": auth})
            for device in (
                Device.objects.filter(
                    assignments__tenant=tenant,
                    assignments__status=DeviceAssignmentStatus.ACTIVE,
                    lifecycle_status__in=[
                        DeviceLifecycleStatus.PENDING_REGISTRATION,
                        DeviceLifecycleStatus.PROVISIONING,
                        DeviceLifecycleStatus.ACTIVE,
                    ],
                )
                .distinct()
                .order_by("device_identifier")
            ):
                eligible.append({"tenant": tenant, "device": device})
    intents.sort(key=lambda item: item["intent"].created_at, reverse=True)
    authorizations.sort(key=lambda item: item["auth"].created_at, reverse=True)
    return render(
        request,
        "webapp/platform/enrollment.html",
        {
            "intents": intents[:30],
            "authorizations": authorizations[:30],
            "eligible": eligible,
        },
    )


@require_POST
@platform_admin_required
def enrollment_create(request):
    tenant = _tenants().filter(pk=request.POST.get("tenant_id")).first()
    if tenant is None:
        messages.error(request, "Tenant tidak ditemukan.")
        return redirect("webapp:platform-enrollment")
    try:
        authorization, token = create_enrollment_authorization(
            actor=request.user,
            tenant_id=tenant.id,
            device_id=request.POST.get("device_id"),
            idempotency_key=f"portal-{uuid.uuid4()}",
        )
    except (Device.DoesNotExist, ValidationError) as error:
        messages.error(request, str(error))
        return redirect("webapp:platform-enrollment")
    response = render(
        request,
        "webapp/platform/enrollment_token.html",
        {
            "authorization": authorization,
            "token": token,
            "tenant": tenant,
        },
    )
    response["Cache-Control"] = "no-store"
    response["Pragma"] = "no-cache"
    return response


@platform_admin_required
def credentials_list(request):
    status = request.GET.get("status", "").strip()
    records = []
    for tenant in _tenants():
        with tenant_database_scope(tenant.id):
            credentials = DeviceCredential.objects.all()
            for credential in credentials.select_related("device").order_by("-created_at")[:200]:
                if status in DeviceCredentialStatus.values and credential.status != status:
                    continue
                records.append({"tenant": tenant, "credential": credential})
    records.sort(key=lambda item: item["credential"].created_at, reverse=True)
    page = _paged(request, records)
    return render(
        request,
        "webapp/platform/credentials.html",
        {
            "page_obj": page,
            "status": status,
            "status_choices": DeviceCredentialStatus.choices,
        },
    )


@require_POST
@platform_admin_required
def credential_revoke(request, device_id, credential_id):
    tenant = _tenants().filter(pk=request.POST.get("tenant_id")).first()
    if tenant is None:
        messages.error(request, "Tenant tidak ditemukan.")
        return redirect("webapp:platform-device-detail", device_id=device_id)
    try:
        revoke_device_credential(
            actor=request.user,
            tenant=tenant,
            device_id=device_id,
            credential_id=credential_id,
        )
        messages.success(request, "Credential dicabut.")
    except (Device.DoesNotExist, DeviceCredential.DoesNotExist, ValidationError) as error:
        messages.error(request, str(error))
    return redirect("webapp:platform-device-detail", device_id=device_id)


@platform_admin_required
def audit_list(request):
    tenant_filter = request.GET.get("tenant", "").strip()
    action_filter = request.GET.get("action", "").strip()
    actor_filter = request.GET.get("actor", "").strip()
    events = []
    for tenant in _tenants():
        if tenant_filter and str(tenant.id) != tenant_filter:
            continue
        with tenant_database_scope(tenant.id):
            queryset = AuditEvent.objects.select_related("actor", "tenant")
            if action_filter:
                queryset = queryset.filter(action__icontains=action_filter)
            if actor_filter:
                queryset = queryset.filter(actor__email__icontains=actor_filter)
            events.extend(queryset[:500])
    events.sort(key=lambda event: event.occurred_at, reverse=True)
    page = _paged(request, events, per_page=40)
    return render(
        request,
        "webapp/platform/audit.html",
        {
            "page_obj": page,
            "tenants": _tenants(),
            "tenant_filter": tenant_filter,
            "action_filter": action_filter,
            "actor_filter": actor_filter,
        },
    )