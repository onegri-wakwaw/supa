"""Compatibility imports; implementation lives in the IAM domain."""
from .iam.authorization import (
    active_membership,
    can_administer_tenant,
    has_platform_role,
    is_platform_admin,
)

__all__ = ["active_membership", "can_administer_tenant", "has_platform_role", "is_platform_admin"]
