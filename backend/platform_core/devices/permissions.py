from rest_framework.permissions import BasePermission

from ..iam.authorization import can_administer_tenant, is_platform_admin


class CanManageTenantDevices(BasePermission):
    message = "Device administration is not allowed for this tenant."

    def has_permission(self, request, view):
        tenant = getattr(request, "tenant", None)
        return bool(
            tenant
            and request.user.is_authenticated
            and (is_platform_admin(request.user) or can_administer_tenant(request.user, tenant))
        )
