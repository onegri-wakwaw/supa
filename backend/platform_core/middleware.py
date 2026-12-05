from django.db import connections, transaction
from django.http import JsonResponse

from .authorization import active_membership, is_platform_admin
from .context import reset_current_tenant_id, set_current_tenant_id
from .models import Tenant, TenantStatus


class TenantContextMiddleware:
    """Validate tenant selection and bind identity/tenant context transaction-locally."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = set_current_tenant_id(None)
        request.tenant = None

        try:
            if not request.user.is_authenticated:
                if request.headers.get("X-Tenant-Slug"):
                    return JsonResponse(
                        {"error": {"code": "authentication_required", "detail": "Authentication is required."}},
                        status=401,
                    )
                return self.get_response(request)

            slug = request.headers.get("X-Tenant-Slug")
            tenant = None
            if slug:
                tenant = Tenant.objects.filter(slug=slug, status=TenantStatus.ACTIVE).first()
                if tenant is None:
                    return JsonResponse(
                        {"error": {"code": "tenant_not_found", "detail": "Tenant is unavailable."}},
                        status=404,
                    )

            platform_admin = is_platform_admin(request.user)
            with transaction.atomic():
                if connections["default"].vendor == "postgresql":
                    tenant_id = str(tenant.pk) if tenant else ""
                    with connections["default"].cursor() as cursor:
                        cursor.execute(
                            "SELECT set_config('app.tenant_id', %s, true), "
                            "set_config('app.user_id', %s, true)",
                            [tenant_id, str(request.user.pk)],
                        )

                if tenant is not None and not platform_admin:
                    if active_membership(request.user, tenant) is None:
                        return JsonResponse(
                            {"error": {"code": "tenant_access_denied", "detail": "Active tenant membership is required."}},
                            status=403,
                        )

                request.tenant = tenant
                if tenant is not None:
                    set_current_tenant_id(tenant.id)
                return self.get_response(request)
        finally:
            reset_current_tenant_id(token)
