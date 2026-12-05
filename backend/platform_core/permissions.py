from rest_framework.permissions import BasePermission
from .authorization import is_platform_admin
class IsPlatformAdmin(BasePermission):
    message="Platform administrator permission is required."
    def has_permission(self,request,view): return is_platform_admin(request.user)
class HasActiveTenant(BasePermission):
    message="A validated active tenant context is required."
    def has_permission(self,request,view): return bool(getattr(request,"tenant",None))
