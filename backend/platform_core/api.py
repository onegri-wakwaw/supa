from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import EntitlementStatus, Membership, MembershipStatus, TenantModuleEntitlement
from .permissions import HasActiveTenant
from .serializers import EntitlementSerializer, MembershipSerializer, UserSerializer


class MeView(APIView):
    def get(self, request):
        return Response(UserSerializer(request.user).data)


class MyTenantsView(ListAPIView):
    serializer_class = MembershipSerializer

    def get_queryset(self):
        return (
            Membership.objects.filter(
                user=self.request.user,
                status=MembershipStatus.ACTIVE,
                tenant__status="active",
            )
            .select_related("tenant")
            .order_by("tenant__name")
        )


class TenantModulesView(ListAPIView):
    permission_classes = [HasActiveTenant]
    serializer_class = EntitlementSerializer

    def get_queryset(self):
        return (
            TenantModuleEntitlement.objects.filter(
                tenant=self.request.tenant,
                status=EntitlementStatus.ENABLED,
                module__status="installed",
            )
            .select_related("module")
            .order_by("module__key")
        )
