"""Render disposable Mosquitto authorization material from Registry state.

This is a software POC renderer, not a broker synchronization or authentication
adapter. The ACL maps the MQTT username to least-privilege topics, and the
certificate-binding map lets the isolated broker plugin prove that the presented
certificate fingerprint is the active Registry credential before it accepts the
connection. Production use also requires an atomic, monitored Registry-to-broker
publication path and a reviewed broker authentication plugin.
"""
import re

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

FINGERPRINT_PATTERN = re.compile(r"[0-9a-f]{64}")


def _eligible_device_credentials(*, tenant: Tenant, moment) -> tuple[set[str], dict[str, str]]:
    """Return eligible device ids and fingerprint-to-device bindings for one tenant.

    The tenant is treated as an untrusted selector. Every row must have a current
    active assignment, active device, active tenant, and a currently valid active
    credential. Malformed fingerprints are skipped so they can never authorize a
    broker connection; they do not abort rendering for unrelated devices.
    """
    if not isinstance(tenant, Tenant) or not tenant.pk:
        raise ValueError("A persisted tenant is required")

    with tenant_database_scope(tenant.id):
        rows = list(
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
            .values_list("device_id", "device__credentials__certificate_fingerprint")
            .distinct()
        )

    device_ids: set[str] = set()
    bindings: dict[str, str] = {}
    for device_id, fingerprint in rows:
        if device_id is None:
            continue
        identity = str(device_id)
        device_ids.add(identity)
        normalized = (fingerprint or "").strip().lower()
        if not FINGERPRINT_PATTERN.fullmatch(normalized):
            continue
        existing = bindings.get(normalized)
        if existing is not None and existing != identity:
            raise ValueError("One certificate fingerprint is bound to multiple devices")
        bindings[normalized] = identity
    return device_ids, bindings


@transaction.atomic
def render_mqtt_device_acl(*, tenant: Tenant, now=None) -> str:
    """Render least-privilege device topic ACLs for currently eligible identities."""
    moment = now or timezone.now()
    device_ids, _bindings = _eligible_device_credentials(tenant=tenant, moment=moment)

    lines = []
    tenant_id = str(tenant.id)
    for identity in sorted(device_ids):
        # IDs come from UUID primary keys, never caller-supplied topic fragments.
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


@transaction.atomic
def render_mqtt_device_certificate_bindings(*, tenant: Tenant, now=None) -> str:
    """Render the active certificate-fingerprint-to-device map for one tenant.

    The isolated broker plugin loads this map and replaces the client username
    with the Registry device only when the TLS client certificate fingerprint is
    present and active. A certificate reissued with the same CN but a different
    serial/fingerprint therefore authenticates as no device at all.
    """
    moment = now or timezone.now()
    _device_ids, bindings = _eligible_device_credentials(tenant=tenant, moment=moment)
    lines = [f"{fingerprint} {identity}" for fingerprint, identity in sorted(bindings.items())]
    return "\n".join(lines)
