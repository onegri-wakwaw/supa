"""Presentation context for the tenant workspace dashboard.

This module is the first increment of the Miselium-to-SUPA web port. It reads
only SUPA-owned platform records that are already tenant-scoped by middleware;
it never imports Miselium models and never performs authorization decisions.
"""

from django.core.paginator import Paginator
from django.db.models import Q

from platform_core.models import (
    AuditEvent,
    DeviceAssignment,
    DeviceAssignmentStatus,
    Membership,
    MembershipStatus,
    TenantRole,
    TenantStatus,
)

ACTIVITY_PAGE_SIZE = 8


def build_tenant_dashboard_context(request):
    """Return the tenant-scoped context for the workspace dashboard."""
    tenant = request.tenant
    membership = getattr(request, "active_membership", None)
    enabled_modules = list(getattr(request, "enabled_modules", ()))
    is_platform_admin = bool(getattr(request, "is_platform_admin", False))

    active_member_count = Membership.objects.filter(
        tenant=tenant,
        status=MembershipStatus.ACTIVE,
    ).count()
    active_device_count = DeviceAssignment.objects.filter(
        tenant=tenant,
        status=DeviceAssignmentStatus.ACTIVE,
    ).count()

    activity_query = request.GET.get("q", "").strip()
    activity = AuditEvent.objects.filter(tenant=tenant).select_related("actor")
    if activity_query:
        activity = activity.filter(
            Q(action__icontains=activity_query)
            | Q(resource_type__icontains=activity_query)
            | Q(actor__email__icontains=activity_query)
        )
    activity_page = Paginator(
        activity.order_by("-occurred_at"),
        ACTIVITY_PAGE_SIZE,
    ).get_page(request.GET.get("page"))

    setup_checklist = None
    if is_platform_admin or (
        membership is not None and membership.role == TenantRole.TENANT_ADMIN
    ):
        setup_checklist = _workspace_checklist(
            tenant=tenant,
            membership=membership,
            is_platform_admin=is_platform_admin,
            enabled_module_count=len(enabled_modules),
            active_member_count=active_member_count,
        )

    return {
        "dashboard_metrics": _dashboard_metrics(
            tenant=tenant,
            enabled_module_count=len(enabled_modules),
            active_member_count=active_member_count,
            active_device_count=active_device_count,
        ),
        "setup_checklist": setup_checklist,
        "activity_page": activity_page,
        "page_obj": activity_page,
        "activity_query": activity_query,
    }


def _dashboard_metrics(
    *,
    tenant,
    enabled_module_count,
    active_member_count,
    active_device_count,
):
    return (
        {
            "label": "Modul aktif",
            "value": enabled_module_count,
            "detail": "Modul yang diaktifkan untuk workspace ini.",
            "icon": "▦",
        },
        {
            "label": "Anggota aktif",
            "value": active_member_count,
            "detail": "Anggota dengan akses aktif ke tenant ini.",
            "icon": "◎",
        },
        {
            "label": "Perangkat terhubung",
            "value": active_device_count,
            "detail": "Perangkat dengan penugasan tenant aktif.",
            "icon": "⌁",
        },
        {
            "label": "Status workspace",
            "value": tenant.get_status_display(),
            "detail": "Status tenant saat ini.",
            "icon": "◈",
            "is_text": True,
        },
    )


def _workspace_checklist(
    *,
    tenant,
    membership,
    is_platform_admin,
    enabled_module_count,
    active_member_count,
):
    """Summarize workspace readiness without changing any tenant state."""
    items = (
        {
            "step": 1,
            "label": "Workspace aktif",
            "detail": "Tenant berstatus aktif.",
            "done": tenant.status == TenantStatus.ACTIVE,
        },
        {
            "step": 2,
            "label": "Administrator workspace",
            "detail": (
                "Administrator platform"
                if is_platform_admin
                else "Administrator tenant"
            ),
            "done": is_platform_admin
            or (
                membership is not None
                and membership.role == TenantRole.TENANT_ADMIN
            ),
        },
        {
            "step": 3,
            "label": "Tim workspace",
            "detail": f"{active_member_count} anggota aktif",
            "done": active_member_count > 0,
        },
        {
            "step": 4,
            "label": "Modul operasional",
            "detail": (
                f"{enabled_module_count} modul aktif"
                if enabled_module_count
                else "Menunggu aktivasi dari administrator platform"
            ),
            "done": enabled_module_count > 0,
        },
    )
    return {
        "items": items,
        "completed_count": sum(1 for item in items if item["done"]),
        "total": len(items),
        "completed": all(item["done"] for item in items),
        "next_step": next(
            (item["step"] for item in items if not item["done"]),
            len(items),
        ),
    }
