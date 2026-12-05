from django.urls import reverse
from django.urls.exceptions import NoReverseMatch

from platform_core.authorization import is_platform_admin
from platform_core.models import TenantRole


def application_context(request):
    """Expose only tenant/module data already authorized and loaded by middleware."""
    tenant = getattr(request, "tenant", None)
    membership = getattr(request, "active_membership", None)
    modules = getattr(request, "enabled_modules", ())

    navigation = []
    for entitlement in modules:
        manifest = entitlement.module.manifest or {}
        for item in manifest.get("navigation", []):
            if not isinstance(item, dict):
                continue
            allowed_roles = item.get("roles", [])
            if not isinstance(allowed_roles, list):
                continue
            if allowed_roles and (membership is None or membership.role not in allowed_roles):
                continue
            try:
                url = reverse(item["url_name"])
            except (KeyError, NoReverseMatch):
                continue
            navigation.append(
                {
                    "label": str(item.get("label") or entitlement.module.name),
                    "url": url,
                    "module_key": entitlement.module.key,
                }
            )

    return {
        "current_tenant": tenant,
        "current_membership": membership,
        "enabled_modules": modules,
        "module_navigation": navigation,
        "is_platform_admin": is_platform_admin(request.user),
        "is_tenant_admin": bool(membership and membership.role == TenantRole.TENANT_ADMIN),
    }
