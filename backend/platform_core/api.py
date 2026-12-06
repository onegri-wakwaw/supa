import hashlib

from rest_framework import serializers, status
from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import (
    EntitlementStatus,
    Membership,
    MembershipStatus,
    PushDevice,
    TenantModuleEntitlement,
)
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


class PushDeviceRegistrationSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=4096, trim_whitespace=True)
    platform = serializers.ChoiceField(choices=("android", "ios", "web"), default="android")
    device_id = serializers.CharField(max_length=160, required=False, allow_blank=True, default="")


class PushDeviceRevocationSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=4096, trim_whitespace=True)


class PushDeviceRegistrationView(APIView):
    """Register or revoke the current user's push endpoint; tokens are never tenant-owned."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = PushDeviceRegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        token = values["token"]
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        device, _ = PushDevice.objects.update_or_create(
            token_hash=token_hash,
            defaults={
                "user": request.user,
                "token": token,
                "platform": values["platform"],
                "device_id": values["device_id"],
                "is_active": True,
            },
        )
        return Response({"id": str(device.id), "active": device.is_active})

    def delete(self, request):
        serializer = PushDeviceRevocationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        token_hash = hashlib.sha256(serializer.validated_data["token"].encode("utf-8")).hexdigest()
        deleted, _ = PushDevice.objects.filter(
            user=request.user, token_hash=token_hash
        ).delete()
        return Response({"revoked": bool(deleted)}, status=status.HTTP_200_OK)
