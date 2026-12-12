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
        module = getattr(entitlement, "module", None)
        if module is None:
            continue
        manifest = getattr(module, "manifest", None)
        entries = manifest.get("navigation", []) if isinstance(manifest, dict) else []
        if not isinstance(entries, list):
            continue
        for item in entries:
            if not isinstance(item, dict):
                continue
            label = item.get("label")
            url_name = item.get("url_name")
            allowed_roles = item.get("roles", [])
            if not isinstance(label, str) or not label.strip():
                continue
            if not isinstance(url_name, str) or not url_name.strip():
                continue
            if not isinstance(allowed_roles, list) or any(
                not isinstance(role, str) for role in allowed_roles
            ):
                continue
            if allowed_roles and (membership is None or membership.role not in allowed_roles):
                continue
            try:
                url = reverse(url_name)
            except NoReverseMatch:
                continue
            navigation.append(
                {
                    "label": label.strip(),
                    "url": url,
                    "module_key": module.key,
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
