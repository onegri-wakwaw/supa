"""Tenant-scoped presentation context for the workspace dashboard."""
from django.core.paginator import Paginator
from django.db.models import Q

from platform_core.models import AuditEvent, Membership, MembershipStatus, TenantRole, TenantStatus

ACTIVITY_PAGE_SIZE = 8


def build_tenant_dashboard_context(request):
    tenant = request.tenant
    membership = getattr(request, "active_membership", None)
    enabled_modules = list(getattr(request, "enabled_modules", ()))
    is_platform_admin = bool(getattr(request, "is_platform_admin", False))
    active_member_count = Membership.objects.filter(
        tenant=tenant, status=MembershipStatus.ACTIVE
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
        activity.order_by("-occurred_at"), ACTIVITY_PAGE_SIZE
    ).get_page(request.GET.get("page"))
    setup_checklist = None
    if is_platform_admin or (
        membership is not None and membership.role == TenantRole.TENANT_ADMIN
    ):
        items = (
            {"step": 1, "label": "Workspace aktif", "detail": "Tenant berstatus aktif.",
             "done": tenant.status == TenantStatus.ACTIVE},
            {"step": 2, "label": "Administrator workspace",
             "detail": "Administrator platform" if is_platform_admin else "Administrator tenant",
             "done": is_platform_admin or (membership is not None and membership.role == TenantRole.TENANT_ADMIN)},
            {"step": 3, "label": "Tim workspace", "detail": f"{active_member_count} anggota aktif",
             "done": active_member_count > 0},
            {"step": 4, "label": "Modul operasional",
             "detail": f"{len(enabled_modules)} modul aktif" if enabled_modules else "Menunggu aktivasi dari administrator platform",
             "done": bool(enabled_modules)},
        )
        setup_checklist = {
            "items": items,
            "completed_count": sum(1 for item in items if item["done"]),
            "total": len(items),
            "completed": all(item["done"] for item in items),
        }
    metrics = (
        {"label": "Modul aktif", "value": len(enabled_modules)},
        {"label": "Anggota aktif", "value": active_member_count},
        {"label": "Status workspace", "value": tenant.get_status_display()},
    )
    return {
        "dashboard_metrics": metrics,
        "setup_checklist": setup_checklist,
        "activity_page": activity_page,
        "page_obj": activity_page,
        "activity_query": activity_query,
    }
