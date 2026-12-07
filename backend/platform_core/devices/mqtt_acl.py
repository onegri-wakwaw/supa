"""Render a disposable Mosquitto device ACL from current Registry state.

This is a software POC renderer, not a broker synchronization or authentication
adapter. Mosquitto's ``use_identity_as_username`` maps the certificate CN, so
an isolated test CA must issue only the registry-bound device UUID. Production
use also requires broker-side certificate-fingerprint authorization and an
atomic, monitored Registry-to-broker publication path.
"""
from django.db import transaction
from django.utils import timezone

from ..models import (
    DeviceAssignment,
    DeviceAssignmentStatus,
    DeviceCredentialStatus,
    DeviceLifecycleStatus,
    Tenant,
    TenantStatus,
)
from ..tenants.services import tenant_database_scope


@transaction.atomic
def render_mqtt_device_acl(*, tenant: Tenant, now=None) -> str:
    """Render least-privilege device topic ACLs for currently eligible identities.

    The caller supplies one tenant; the tenant is still treated as an untrusted
    selector and every row must have a current active assignment, active device,
    active tenant, and at least one currently valid active credential. A missing
    or suspended identity produces no ACL grant (Mosquitto's default deny).
    """
    if not isinstance(tenant, Tenant) or not tenant.pk:
        raise ValueError("A persisted tenant is required")
    moment = now or timezone.now()

    with tenant_database_scope(tenant.id):
        device_ids = list(
            DeviceAssignment.objects.filter(
                tenant_id=tenant.id,
                tenant__status=TenantStatus.ACTIVE,
                status=DeviceAssignmentStatus.ACTIVE,
                device__lifecycle_status=DeviceLifecycleStatus.ACTIVE,
                device__credentials__status=DeviceCredentialStatus.ACTIVE,
                device__credentials__revoked_at__isnull=True,
                device__credentials__valid_from__lte=moment,
                device__credentials__expires_at__gt=moment,
            )
            .order_by("device_id")
            .values_list("device_id", flat=True)
            .distinct()
        )

    lines = []
    tenant_id = str(tenant.id)
    for device_id in device_ids:
        # IDs come from UUID primary keys, never caller-supplied topic fragments.
        identity = str(device_id)
        topic_root = f"platform/{tenant_id}/devices/{identity}"
        lines.extend(
            (
                f"user {identity}",
                f"topic write {topic_root}/telemetry",
                f"topic write {topic_root}/heartbeat",
                f"topic write {topic_root}/status",
                f"topic read {topic_root}/command",
                f"topic read {topic_root}/configuration",
                f"topic write {topic_root}/command_ack",
                "",
            )
        )
    return "\n".join(lines)
