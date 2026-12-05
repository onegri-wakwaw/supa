from rest_framework import serializers
from .models import Membership, ModuleManifest, Tenant, TenantModuleEntitlement

class UserSerializer(serializers.Serializer):
    id=serializers.IntegerField()
    email=serializers.EmailField()
    first_name=serializers.CharField()
    last_name=serializers.CharField()

class TenantSerializer(serializers.ModelSerializer):
    class Meta:
        model=Tenant
        fields=("id","name","slug","status")

class MembershipSerializer(serializers.ModelSerializer):
    tenant=TenantSerializer(read_only=True)
    class Meta:
        model=Membership
        fields=("id","tenant","role","status")

class ModuleSerializer(serializers.ModelSerializer):
    class Meta:
        model=ModuleManifest
        fields=("key","name","description","version","status","manifest")

class EntitlementSerializer(serializers.ModelSerializer):
    module=ModuleSerializer(read_only=True)
    class Meta:
        model=TenantModuleEntitlement
        fields=("module","status")
