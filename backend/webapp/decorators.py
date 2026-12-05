from functools import wraps

from django.http import HttpResponseForbidden
from django.shortcuts import redirect


def require_tenant_module(module_key, *, roles=None):
    """Protect a server-rendered module route using middleware-validated request context."""
    allowed_roles = set(roles or ())

    def decorate(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect("webapp:login")
            if request.tenant is None:
                return redirect("webapp:switch-tenant")
            enabled_keys = {
                entitlement.module.key for entitlement in getattr(request, "enabled_modules", ())
            }
            if module_key not in enabled_keys:
                return HttpResponseForbidden("This module is not enabled for the selected tenant.")
            membership = getattr(request, "active_membership", None)
            if allowed_roles and (
                membership is None or membership.role not in allowed_roles
            ):
                return HttpResponseForbidden("Your tenant role cannot access this module route.")
            return view(request, *args, **kwargs)

        return wrapped

    return decorate
