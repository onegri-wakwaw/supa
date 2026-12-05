from rest_framework.response import Response
from rest_framework.views import APIView
from .models import EntitlementStatus, Membership, MembershipStatus, TenantModuleEntitlement
from .permissions import HasActiveTenant
from .serializers import EntitlementSerializer, MembershipSerializer, UserSerializer

class MeView(APIView):
    def get(self,request): return Response(UserSerializer(request.user).data)

class MyTenantsView(APIView):
    def get(self,request):
        qs=Membership.objects.filter(user=request.user,status=MembershipStatus.ACTIVE,tenant__status="active").select_related("tenant")
        return Response(MembershipSerializer(qs,many=True).data)

class TenantModulesView(APIView):
    permission_classes=[HasActiveTenant]
    def get(self,request):
        qs=TenantModuleEntitlement.objects.filter(tenant=request.tenant,status=EntitlementStatus.ENABLED,module__status="installed").select_related("module")
        return Response(EntitlementSerializer(qs,many=True).data)
