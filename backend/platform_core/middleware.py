from django.http import JsonResponse
from .authorization import active_membership, is_platform_admin
from .context import reset_current_tenant_id, set_current_tenant_id
from .models import Tenant, TenantStatus

class TenantContextMiddleware:
    """X-Tenant-Slug selects context; it never grants access by itself."""
    def __init__(self,get_response): self.get_response=get_response
    def __call__(self,request):
        token=set_current_tenant_id(None)
        request.tenant=None
        try:
            slug=request.headers.get("X-Tenant-Slug")
            if slug:
                if not request.user.is_authenticated:
                    return JsonResponse({"error":{"code":"authentication_required","detail":"Authentication is required."}},status=401)
                tenant=Tenant.objects.filter(slug=slug,status=TenantStatus.ACTIVE).first()
                if tenant is None:
                    return JsonResponse({"error":{"code":"tenant_not_found","detail":"Tenant is unavailable."}},status=404)
                if not is_platform_admin(request.user) and active_membership(request.user,tenant) is None:
                    return JsonResponse({"error":{"code":"tenant_access_denied","detail":"Active tenant membership is required."}},status=403)
                request.tenant=tenant
                set_current_tenant_id(tenant.id)
            return self.get_response(request)
        finally:
            reset_current_tenant_id(token)
