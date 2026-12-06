from django.db import connections, transaction
from django.http import JsonResponse
from rest_framework.exceptions import AuthenticationFailed

from ..identity.authentication import OIDCBearerAuthentication
from ..iam.authorization import active_membership, is_platform_admin
from .context import reset_current_tenant_id, set_current_tenant_id
from ..models import EntitlementStatus, Tenant, TenantModuleEntitlement, TenantStatus


class TenantContextMiddleware:
    """Resolve browser session/API header tenant and bind its database scope."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = set_current_tenant_id(None)
        request.tenant = None
        request.active_membership = None
        request.enabled_modules = ()
        request.is_platform_admin = False

        try:
            if (
                request.path.startswith("/api/")
                and request.headers.get("Authorization", "").lower().startswith("bearer ")
            ):
                try:
                    bearer_auth = OIDCBearerAuthentication().authenticate(request)
                except AuthenticationFailed as exc:
                    return JsonResponse(
                        {"error": {"code": "authentication_failed", "detail": str(exc.detail)}},
                        status=401,
                    )
                if bearer_auth is not None:
                    request.user, request.auth = bearer_auth
                    request._supa_oidc_auth = bearer_auth

            if not request.user.is_authenticated:
                if request.headers.get("X-Tenant-Slug"):
                    return JsonResponse(
                        {"error": {"code": "authentication_required", "detail": "Authentication is required."}},
                        status=401,
                    )
                return self.get_response(request)

            platform_admin = is_platform_admin(request.user)
            request.is_platform_admin = platform_admin
            is_api_request = request.path.startswith("/api/")
            header_slug = request.headers.get("X-Tenant-Slug")
            session = getattr(request, "session", {})
            session_slug = session.get("supa_tenant_slug") if not is_api_request else None
            slug = header_slug or session_slug

            with transaction.atomic():
                connection = connections["default"]
                if connection.vendor == "postgresql":
                    with connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT set_config('app.tenant_id', %s, true), "
                            "set_config('app.user_id', %s, true)",
                            ["", str(request.user.pk)],
                        )

                tenant = None
                if slug:
                    tenant = Tenant.objects.filter(slug=slug, status=TenantStatus.ACTIVE).first()
                    if tenant is None:
                        if header_slug:
                            return JsonResponse(
                                {"error": {"code": "tenant_not_found", "detail": "Tenant is unavailable."}},
                                status=404,
                            )
                        session.pop("supa_tenant_slug", None)

                membership = None
                if tenant is not None and not platform_admin:
                    membership = active_membership(request.user, tenant)
                    if membership is None:
                        if header_slug:
                            return JsonResponse(
                                {"error": {"code": "tenant_access_denied", "detail": "Active tenant membership is required."}},
                                status=403,
                            )
                        session.pop("supa_tenant_slug", None)
                        tenant = None

                if tenant is not None:
                    if connection.vendor == "postgresql":
                        with connection.cursor() as cursor:
                            cursor.execute(
                                "SELECT set_config('app.tenant_id', %s, true)",
                                [str(tenant.pk)],
                            )
                    request.tenant = tenant
                    request.active_membership = membership
                    request.enabled_modules = tuple(
                        TenantModuleEntitlement.objects.filter(
                            tenant=tenant,
                            status=EntitlementStatus.ENABLED,
                            module__status="installed",
                        ).select_related("module").order_by("module__key")
                    )
                    set_current_tenant_id(tenant.id)

                return self.get_response(request)
        finally:
            reset_current_tenant_id(token)
