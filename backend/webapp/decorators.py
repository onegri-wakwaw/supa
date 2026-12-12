from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.http import HttpResponseForbidden
from django.shortcuts import redirect


def require_tenant_module(module_key, *, roles=None):
    """Protect a server-rendered module route using middleware-validated request context."""
    allowed_roles = set(roles or ())
    if not isinstance(module_key, str) or not module_key.strip():
        raise ValueError("module_key must be a non-empty string")
    if any(not isinstance(role, str) or not role for role in allowed_roles):
        raise ValueError("roles must contain non-empty role names")

    def decorate(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if request.tenant is None:
                return redirect("webapp:switch-tenant")
            enabled_keys = {
                entitlement.module.key
                for entitlement in getattr(request, "enabled_modules", ())
                if getattr(entitlement, "module", None) is not None
            }
            if module_key not in enabled_keys:
                return HttpResponseForbidden(
                    "This module is not enabled for the selected tenant."
                )
            membership = getattr(request, "active_membership", None)
            if allowed_roles and (
                membership is None or membership.role not in allowed_roles
            ):
                return HttpResponseForbidden(
                    "Your tenant role cannot access this module route."
                )
            return view(request, *args, **kwargs)

        return wrapped

    return decorate
