"""Domain-organized model declarations for the platform_core Django app.

All models intentionally retain the existing app label (platform_core).
The package exports the legacy public model names for backwards compatibility.
"""
from .identity import ExternalIdentity, User, UserManager
from .tenants import Tenant, TenantStatus
from .iam import (
    Membership,
    MembershipStatus,
    PlatformRole,
    TenantRole,
    UserPlatformRole,
)
from .modules import (
    EntitlementStatus,
    ModuleManifest,
    ModuleStatus,
    TenantModuleEntitlement,
    TenantOwnedModel,
)
from .registration import RegistrationStatus, TenantRegistrationApplication, TenantRegistrationEvent
from .audit import AuditEvent
from .events import IdempotencyRecord, IdempotencyState, InboxMessage, OutboxEvent
from .integrations import PushDevice, PushPlatform
from ..devices.models import (
    Device,
    DeviceAssignment,
    DeviceAssignmentStatus,
    DeviceCapability,
    DeviceConnectionState,
    DeviceCredential,
    DeviceEnrollmentAuthorization,
    DeviceIssuanceIntent,
    EnrollmentIntentStatus,
    DeviceCredentialStatus,
    DeviceLifecycleStatus,
    DeviceStatus,
)

# Preserve the import path serialized by the original initial migration.
UserManager.__module__ = __name__

__all__ = [
    "UserManager",
    "User",
    "ExternalIdentity",
    "Tenant",
    "TenantStatus",
    "PlatformRole",
    "UserPlatformRole",
    "MembershipStatus",
    "TenantRole",
    "Membership",
    "ModuleStatus",
    "ModuleManifest",
    "EntitlementStatus",
    "TenantModuleEntitlement",
    "TenantOwnedModel",
    "AuditEvent",
    "RegistrationStatus",
    "TenantRegistrationApplication",
    "TenantRegistrationEvent",
    "IdempotencyState",
    "IdempotencyRecord",
    "OutboxEvent",
    "InboxMessage",
    "PushPlatform",
    "PushDevice",
    "DeviceLifecycleStatus",
    "DeviceAssignmentStatus",
    "DeviceCredentialStatus",
    "DeviceConnectionState",
    "Device",
    "DeviceAssignment",
    "DeviceCredential",
    "DeviceEnrollmentAuthorization",
    "DeviceIssuanceIntent",
    "EnrollmentIntentStatus",
    "DeviceCapability",
    "DeviceStatus",
]
