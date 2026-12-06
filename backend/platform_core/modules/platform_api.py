from django.core.exceptions import ValidationError
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from ..models import ModuleManifest, Tenant
from ..iam.permissions import IsPlatformAdmin
from ..serializers import ModuleSerializer, TenantSerializer
from ..tenants.services import approve_tenant
from .services import mark_module_installed, set_module_entitlement


class PlatformTenantsView(APIView):
    permission_classes = [IsPlatformAdmin]

    def get(self, request):
        tenants = Tenant.objects.all()
        return Response(TenantSerializer(tenants, many=True).data)


class PlatformModulesView(APIView):
    permission_classes = [IsPlatformAdmin]

    def get(self, request):
        modules = ModuleManifest.objects.all()
        return Response(ModuleSerializer(modules, many=True).data)


class PlatformTenantApprovalView(APIView):
    permission_classes = [IsPlatformAdmin]

    def post(self, request, tenant_id):
        try:
            tenant = approve_tenant(tenant_id=tenant_id, actor=request.user)
        except (Tenant.DoesNotExist, ValidationError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(TenantSerializer(tenant).data)


class PlatformModuleInstallView(APIView):
    permission_classes = [IsPlatformAdmin]

    def post(self, request, module_key):
        try:
            module = mark_module_installed(module_key=module_key, actor=request.user)
        except (ModuleManifest.DoesNotExist, ValidationError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(ModuleSerializer(module).data)


class PlatformTenantEntitlementView(APIView):
    permission_classes = [IsPlatformAdmin]

    def put(self, request, tenant_id, module_key):
        enabled = request.data.get("enabled")
        if not isinstance(enabled, bool):
            return Response({"detail": "'enabled' must be a boolean."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            entitlement = set_module_entitlement(
                tenant_id=tenant_id, module_key=module_key, enabled=enabled, actor=request.user
            )
        except (Tenant.DoesNotExist, ModuleManifest.DoesNotExist, ValidationError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"tenant_id": str(tenant_id), "module_key": module_key, "status": entitlement.status})
