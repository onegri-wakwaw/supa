import uuid
from django.db import models
from django.utils import timezone
from .identity import User
from .tenants import Tenant

class PlatformRole(models.TextChoices):
    PLATFORM_ADMIN = "platform_admin", "Platform administrator"
    PLATFORM_SUPPORT = "platform_support", "Platform support"

class UserPlatformRole(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="platform_roles")
    role = models.CharField(max_length=40, choices=PlatformRole.choices)
    granted_at = models.DateTimeField(default=timezone.now)
    granted_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name="platform_roles_granted"
    )

    class Meta:
        constraints = [models.UniqueConstraint(fields=("user", "role"), name="uq_user_platform_role")]

class MembershipStatus(models.TextChoices):
    INVITED = "invited", "Invited"
    ACTIVE = "active", "Active"
    SUSPENDED = "suspended", "Suspended"
    REMOVED = "removed", "Removed"

class TenantRole(models.TextChoices):
    TENANT_ADMIN = "tenant_admin", "Tenant administrator"
    MANAGER = "manager", "Manager"
    MEMBER = "member", "Member"

class Membership(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="memberships")
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="memberships")
    role = models.CharField(max_length=30, choices=TenantRole.choices, default=TenantRole.MEMBER)
    status = models.CharField(max_length=20, choices=MembershipStatus.choices, default=MembershipStatus.INVITED)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("tenant", "user"), name="uq_tenant_user_membership")]
        indexes = [models.Index(fields=("user", "status"), name="ix_membership_user_status")]

