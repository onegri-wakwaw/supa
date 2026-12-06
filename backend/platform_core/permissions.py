"""Compatibility imports; implementation lives in the IAM domain."""
from .iam.permissions import HasActiveTenant, IsPlatformAdmin

__all__ = ["HasActiveTenant", "IsPlatformAdmin"]
