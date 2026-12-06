from ..models import Membership, MembershipStatus, PlatformRole, UserPlatformRole

def has_platform_role(user, role: str) -> bool:
    return bool(user.is_authenticated and UserPlatformRole.objects.filter(user=user, role=role).exists())
def is_platform_admin(user) -> bool:
    return bool(user.is_authenticated and (user.is_superuser or has_platform_role(user, PlatformRole.PLATFORM_ADMIN)))
def active_membership(user, tenant):
    if not user.is_authenticated: return None
    return Membership.objects.filter(user=user, tenant=tenant, status=MembershipStatus.ACTIVE).first()
def can_administer_tenant(user, tenant) -> bool:
    membership=active_membership(user,tenant)
    return bool(membership and membership.role=="tenant_admin")
