import uuid
from contextlib import contextmanager

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, connections, transaction
from django.utils import timezone

from ..audit.persistence import record_audit_event
from ..iam.authorization import can_administer_tenant, is_platform_admin
from ..models import (
    Device,
    DeviceAssignment,
    DeviceAssignmentStatus,
    DeviceCapability,
    DeviceCredential,
    DeviceCredentialStatus,
    DeviceLifecycleStatus,
    DeviceStatus,
    Tenant,
    TenantStatus,
)
from ..tenants.services import tenant_database_scope
from .models import validate_json_object


@contextmanager
def device_row_scope(device_id):
    """Temporarily permit one known platform device row for trusted services."""
    if connections["default"].vendor != "postgresql":
        yield
        return

    with connections["default"].cursor() as cursor:
        cursor.execute("SELECT current_setting('app.device_scope_id', true)")
        previous_device_id = cursor.fetchone()[0] or ""
        cursor.execute("SELECT set_config('app.device_scope_id', %s, true)", [str(device_id)])
    try:
        yield
    finally:
        with connections["default"].cursor() as cursor:
            cursor.execute("SELECT set_config('app.device_scope_id', %s, true)", [previous_device_id])


def _require_tenant_device_admin(*, actor, tenant):
    if not actor or not actor.is_authenticated:
        raise PermissionDenied("An authenticated platform or tenant administrator is required.")
    if not is_platform_admin(actor) and not can_administer_tenant(actor, tenant):
        raise PermissionDenied("Device administration is not allowed for this tenant.")
    if tenant.status != TenantStatus.ACTIVE:
        raise ValidationError("Devices can only be managed for active tenants.")


def _get_active_assignment(*, device_id, tenant):
    return DeviceAssignment.objects.select_for_update().filter(
        device_id=device_id,
        tenant=tenant,
        status=DeviceAssignmentStatus.ACTIVE,
    ).first()


def get_assigned_device(*, device_id, tenant, for_update=False):
    queryset = Device.objects.filter(
        pk=device_id,
        assignments__tenant=tenant,
        assignments__status=DeviceAssignmentStatus.ACTIVE,
    )
    if for_update:
        queryset = queryset.select_for_update(of=("self",))
    try:
        return queryset.get()
    except Device.DoesNotExist as exc:
        raise Device.DoesNotExist("Device is not assigned to the selected tenant.") from exc


def list_assigned_devices(*, tenant):
    return Device.objects.filter(
        assignments__tenant=tenant,
        assignments__status=DeviceAssignmentStatus.ACTIVE,
    ).distinct().select_related("status").order_by("device_identifier")


@transaction.atomic
def register_device(
    *, actor, tenant, device_identifier, device_type, manufacturer="", model="", serial_number="",
    metadata=None, correlation_id=None,
):
    _require_tenant_device_admin(actor=actor, tenant=tenant)
    device_identifier = str(device_identifier).strip()
    device_type = str(device_type).strip()
    if not device_identifier or len(device_identifier) > 160:
        raise ValidationError({"device_identifier": "A non-empty identifier of at most 160 characters is required."})
    if not device_type or len(device_type) > 80:
        raise ValidationError({"device_type": "A non-empty device type of at most 80 characters is required."})
    metadata = {} if metadata is None else metadata
    validate_json_object(metadata)
    optional_values = {
        "manufacturer": (str(manufacturer).strip(), 120),
        "model": (str(model).strip(), 120),
        "serial_number": (str(serial_number).strip(), 160),
    }
    for field, (value, max_length) in optional_values.items():
        if len(value) > max_length:
            raise ValidationError({field: f"Must be at most {max_length} characters."})

    with tenant_database_scope(tenant.id):
        if Device.objects.filter(device_identifier=device_identifier).exists():
            raise ValidationError({"device_identifier": "This device identifier is already registered."})
        device_id = uuid.uuid4()
        try:
            with transaction.atomic():
                with device_row_scope(device_id):
                    device = Device.objects.create(
                        id=device_id,
                        device_identifier=device_identifier,
                        device_type=device_type,
                        manufacturer=str(manufacturer).strip(),
                        model=str(model).strip(),
                        serial_number=str(serial_number).strip(),
                        metadata=metadata,
                        lifecycle_status=DeviceLifecycleStatus.PENDING_REGISTRATION,
                    )
                    assignment = DeviceAssignment.objects.create(
                        device=device,
                        tenant=tenant,
                        assigned_by=actor,
                    )
        except IntegrityError as exc:
            raise ValidationError({"device_identifier": "Device registration conflicts with an existing record."}) from exc

        record_audit_event(
            action="device.registered",
            actor=actor,
            tenant=tenant,
            resource_type="device",
            resource_id=device.id,
            metadata={"device_identifier": device.device_identifier, "assignment_id": str(assignment.id)},
            correlation_id=correlation_id,
        )
    return device


@transaction.atomic
def update_device_metadata(*, actor, tenant, device_id, changes, correlation_id=None):
    _require_tenant_device_admin(actor=actor, tenant=tenant)
    allowed_fields = {"device_type", "manufacturer", "model", "serial_number", "metadata"}
    if not changes or not set(changes).issubset(allowed_fields):
        raise ValidationError("Only device type, manufacturer, model, serial number, and metadata may be updated.")
    if "metadata" in changes:
        validate_json_object(changes["metadata"])

    with tenant_database_scope(tenant.id):
        device = get_assigned_device(device_id=device_id, tenant=tenant, for_update=True)
        max_lengths = {"device_type": 80, "manufacturer": 120, "model": 120, "serial_number": 160}
        for field, value in changes.items():
            if field == "metadata":
                setattr(device, field, value)
            else:
                value = str(value).strip()
                if field == "device_type" and not value:
                    raise ValidationError({field: "This field cannot be empty."})
                if len(value) > max_lengths[field]:
                    raise ValidationError({field: f"Must be at most {max_lengths[field]} characters."})
                setattr(device, field, value)
        device.save(update_fields=(*changes.keys(), "updated_at"))
        record_audit_event(
            action="device.metadata.updated",
            actor=actor,
            tenant=tenant,
            resource_type="device",
            resource_id=device.id,
            metadata={"changed_fields": sorted(changes)},
            correlation_id=correlation_id,
        )
    return device


_LIFECYCLE_TRANSITIONS = {
    DeviceLifecycleStatus.PENDING_REGISTRATION: {
        DeviceLifecycleStatus.PROVISIONING,
        DeviceLifecycleStatus.SUSPENDED,
        DeviceLifecycleStatus.REVOKED,
        DeviceLifecycleStatus.RETIRED,
    },
    DeviceLifecycleStatus.PROVISIONING: {
        DeviceLifecycleStatus.ACTIVE,
        DeviceLifecycleStatus.SUSPENDED,
        DeviceLifecycleStatus.REVOKED,
        DeviceLifecycleStatus.RETIRED,
    },
    DeviceLifecycleStatus.ACTIVE: {
        DeviceLifecycleStatus.SUSPENDED,
        DeviceLifecycleStatus.REVOKED,
        DeviceLifecycleStatus.RETIRED,
    },
    DeviceLifecycleStatus.SUSPENDED: {
        DeviceLifecycleStatus.ACTIVE,
        DeviceLifecycleStatus.REVOKED,
        DeviceLifecycleStatus.RETIRED,
    },
    DeviceLifecycleStatus.REVOKED: {DeviceLifecycleStatus.RETIRED},
    DeviceLifecycleStatus.RETIRED: set(),
}


def _has_valid_device_credential(*, device, moment=None):
    moment = moment or timezone.now()
    return DeviceCredential.objects.filter(
        device=device,
        status=DeviceCredentialStatus.ACTIVE,
        revoked_at__isnull=True,
        valid_from__lte=moment,
        expires_at__gt=moment,
    ).exists()


def _force_device_reprovisioning(*, device, actor, tenant, reason, correlation_id=None):
    """Disable a device and revoke its credentials before an assignment boundary."""
    revoked_at = timezone.now()
    with device_row_scope(device.id):
        for credential in DeviceCredential.objects.select_for_update().filter(
            device=device,
            status__in=(DeviceCredentialStatus.PENDING, DeviceCredentialStatus.ACTIVE),
        ):
            credential.status = DeviceCredentialStatus.REVOKED
            credential.revoked_at = revoked_at
            credential.save(update_fields=("status", "revoked_at"))
            record_audit_event(
                action="device.credential.revoked",
                actor=actor,
                tenant=tenant,
                resource_type="device_credential",
                resource_id=credential.id,
                metadata={"device_id": str(device.id), "reason": reason},
                correlation_id=correlation_id,
            )

        if device.lifecycle_status not in {DeviceLifecycleStatus.REVOKED, DeviceLifecycleStatus.RETIRED}:
            old_status = device.lifecycle_status
            if old_status != DeviceLifecycleStatus.PROVISIONING:
                device.lifecycle_status = DeviceLifecycleStatus.PROVISIONING
                device.save(update_fields=("lifecycle_status", "updated_at"))
                record_audit_event(
                    action="device.provisioning.initiated",
                    actor=actor,
                    tenant=tenant,
                    resource_type="device",
                    resource_id=device.id,
                    metadata={
                        "from_status": old_status,
                        "to_status": DeviceLifecycleStatus.PROVISIONING,
                        "reason": reason,
                    },
                    correlation_id=correlation_id,
                )


@transaction.atomic
def transition_device_lifecycle(*, actor, tenant, device_id, target_status, correlation_id=None):
    _require_tenant_device_admin(actor=actor, tenant=tenant)
    try:
        target_status = DeviceLifecycleStatus(target_status)
    except ValueError as exc:
        raise ValidationError({"lifecycle_status": "Unsupported device lifecycle status."}) from exc

    with tenant_database_scope(tenant.id):
        device = get_assigned_device(device_id=device_id, tenant=tenant, for_update=True)
        if target_status not in _LIFECYCLE_TRANSITIONS[device.lifecycle_status]:
            raise ValidationError(
                f"Transition from {device.lifecycle_status} to {target_status} is not allowed."
            )
        if target_status == DeviceLifecycleStatus.ACTIVE:
            if not _get_active_assignment(device_id=device.id, tenant=tenant):
                raise ValidationError("An active tenant assignment is required to activate a device.")
            if not _has_valid_device_credential(device=device):
                raise ValidationError("A currently valid, verified mTLS certificate is required to activate a device.")

        old_status = device.lifecycle_status
        device.lifecycle_status = target_status
        device.save(update_fields=("lifecycle_status", "updated_at"))
        if target_status in {DeviceLifecycleStatus.REVOKED, DeviceLifecycleStatus.RETIRED}:
            revoked_at = timezone.now()
            for credential in DeviceCredential.objects.select_for_update().filter(
                device=device,
                status__in=(DeviceCredentialStatus.PENDING, DeviceCredentialStatus.ACTIVE),
            ):
                credential.status = DeviceCredentialStatus.REVOKED
                credential.revoked_at = revoked_at
                credential.save(update_fields=("status", "revoked_at"))
                record_audit_event(
                    action="device.credential.revoked",
                    actor=actor,
                    tenant=tenant,
                    resource_type="device_credential",
                    resource_id=credential.id,
                    metadata={"device_id": str(device.id), "reason": target_status},
                    correlation_id=correlation_id,
                )
        action = {
            DeviceLifecycleStatus.PROVISIONING: "device.provisioning.initiated",
            DeviceLifecycleStatus.ACTIVE: "device.reactivated" if old_status == DeviceLifecycleStatus.SUSPENDED else "device.activated",
            DeviceLifecycleStatus.SUSPENDED: "device.suspended",
            DeviceLifecycleStatus.REVOKED: "device.revoked",
            DeviceLifecycleStatus.RETIRED: "device.retired",
        }.get(target_status)
        record_audit_event(
            action=action,
            actor=actor,
            tenant=tenant,
            resource_type="device",
            resource_id=device.id,
            metadata={"from_status": old_status, "to_status": target_status},
            correlation_id=correlation_id,
        )
    return device


@transaction.atomic
def release_device_assignment(*, actor, tenant, device_id, correlation_id=None):
    _require_tenant_device_admin(actor=actor, tenant=tenant)
    with tenant_database_scope(tenant.id):
        device = get_assigned_device(device_id=device_id, tenant=tenant, for_update=True)
        assignment = _get_active_assignment(device_id=device.id, tenant=tenant)
        if assignment is None:
            raise ValidationError("The device has no active assignment in this tenant.")
        _force_device_reprovisioning(
            device=device,
            actor=actor,
            tenant=tenant,
            reason="assignment_released",
            correlation_id=correlation_id,
        )
        assignment.status = DeviceAssignmentStatus.RELEASED
        assignment.released_at = timezone.now()
        assignment.released_by = actor
        with device_row_scope(device.id):
            assignment.save(update_fields=("status", "released_at", "released_by"))
        record_audit_event(
            action="device.assignment.released",
            actor=actor,
            tenant=tenant,
            resource_type="device_assignment",
            resource_id=assignment.id,
            metadata={"device_id": str(device.id)},
            correlation_id=correlation_id,
        )
    return assignment


def _latest_assignment_for_device(*, device_id):
    latest = None
    for tenant_id in Tenant.objects.order_by("id").values_list("id", flat=True):
        with tenant_database_scope(tenant_id):
            candidate = (
                DeviceAssignment.objects.filter(device_id=device_id)
                .order_by("-assigned_at", "-id")
                .first()
            )
        if candidate and (
            latest is None
            or (candidate.assigned_at, str(candidate.id))
            > (latest.assigned_at, str(latest.id))
        ):
            latest = candidate
    return latest


@transaction.atomic
def reassign_device(
    *, actor, device_id, previous_tenant_id, new_tenant_id, correlation_id=None,
):
    if not is_platform_admin(actor):
        raise PermissionDenied("Only a platform administrator may reassign a device.")
    if str(previous_tenant_id) == str(new_tenant_id):
        raise ValidationError("The previous and new tenant must be different.")
    try:
        previous_tenant = Tenant.objects.get(pk=previous_tenant_id)
        new_tenant = Tenant.objects.get(pk=new_tenant_id)
    except Tenant.DoesNotExist as exc:
        raise ValidationError("The source or destination tenant does not exist.") from exc
    if new_tenant.status != TenantStatus.ACTIVE:
        raise ValidationError("A device can only be assigned to an active tenant.")

    with device_row_scope(device_id):
        try:
            device = Device.objects.select_for_update().get(pk=device_id)
        except Device.DoesNotExist as exc:
            raise Device.DoesNotExist("Device does not exist.") from exc

    latest = _latest_assignment_for_device(device_id=device.id)
    if (
        latest is None
        or latest.tenant_id != previous_tenant.id
        or latest.status != DeviceAssignmentStatus.RELEASED
    ):
        raise ValidationError("The latest assignment must be explicitly released before reassignment.")
    if device.lifecycle_status in {DeviceLifecycleStatus.REVOKED, DeviceLifecycleStatus.RETIRED}:
        raise ValidationError("Revoked or retired devices cannot be reassigned.")

    # Repeat the safety boundary here so legacy releases cannot transfer active credentials.
    with tenant_database_scope(previous_tenant.id):
        _force_device_reprovisioning(
            device=device,
            actor=actor,
            tenant=previous_tenant,
            reason="assignment_reassigned",
            correlation_id=correlation_id,
        )

    with tenant_database_scope(new_tenant.id):
        try:
            with transaction.atomic():
                with device_row_scope(device.id):
                    assignment = DeviceAssignment.objects.create(
                        device=device,
                        tenant=new_tenant,
                        assigned_by=actor,
                    )
        except IntegrityError as exc:
            raise ValidationError("The device already has an active assignment.") from exc
        record_audit_event(
            action="device.assignment.reassigned",
            actor=actor,
            tenant=new_tenant,
            resource_type="device_assignment",
            resource_id=assignment.id,
            metadata={
                "device_id": str(device.id),
                "previous_tenant_id": str(previous_tenant.id),
            },
            correlation_id=correlation_id,
        )
    return assignment


@transaction.atomic
def upsert_device_capability(
    *, actor, tenant, device_id, capability_code, capability_version, configuration,
    correlation_id=None,
):
    _require_tenant_device_admin(actor=actor, tenant=tenant)
    capability_code = str(capability_code).strip()
    capability_version = str(capability_version).strip()
    if not capability_code or not capability_version:
        raise ValidationError("Capability code and version are required.")
    validate_json_object(configuration)
    with tenant_database_scope(tenant.id):
        device = get_assigned_device(device_id=device_id, tenant=tenant, for_update=True)
        if device.lifecycle_status in {DeviceLifecycleStatus.REVOKED, DeviceLifecycleStatus.RETIRED}:
            raise ValidationError("Capabilities cannot be changed on revoked or retired devices.")
        capability, created = DeviceCapability.objects.get_or_create(
            device=device,
            capability_code=capability_code,
            defaults={"capability_version": capability_version, "configuration": configuration},
        )
        if not created:
            capability.capability_version = capability_version
            capability.configuration = configuration
            capability.full_clean()
            capability.save(update_fields=("capability_version", "configuration", "updated_at"))
        else:
            capability.full_clean()
        record_audit_event(
            action="device.capability.registered" if created else "device.capability.updated",
            actor=actor,
            tenant=tenant,
            resource_type="device_capability",
            resource_id=capability.id,
            metadata={"device_id": str(device.id), "capability_code": capability.capability_code},
            correlation_id=correlation_id,
        )
    return capability


@transaction.atomic
def update_device_status(
    *, tenant, device_id, connection_state, last_seen_at=None, last_heartbeat_at=None,
    firmware_version=None, health_metadata=None,
):
    """Update the latest snapshot for a trusted integration; this is not a telemetry API."""
    from .models import DeviceConnectionState

    with tenant_database_scope(tenant.id):
        device = get_assigned_device(device_id=device_id, tenant=tenant, for_update=True)
        if device.lifecycle_status in {DeviceLifecycleStatus.REVOKED, DeviceLifecycleStatus.RETIRED}:
            raise ValidationError("Revoked or retired devices cannot report status.")
        try:
            connection_state = DeviceConnectionState(connection_state)
        except ValueError as exc:
            raise ValidationError({"connection_state": "Unsupported connection state."}) from exc
        health_metadata = {} if health_metadata is None else health_metadata
        validate_json_object(health_metadata)
        status_row, _created = DeviceStatus.objects.get_or_create(device=device)
        if last_seen_at is not None and status_row.last_seen_at and last_seen_at < status_row.last_seen_at:
            raise ValidationError({"last_seen_at": "A stale status update cannot move last-seen time backwards."})
        if (
            last_heartbeat_at is not None
            and status_row.last_heartbeat_at
            and last_heartbeat_at < status_row.last_heartbeat_at
        ):
            raise ValidationError(
                {"last_heartbeat_at": "A stale status update cannot move heartbeat time backwards."}
            )
        status_row.connection_state = connection_state
        if last_seen_at is not None:
            status_row.last_seen_at = last_seen_at
        if last_heartbeat_at is not None:
            status_row.last_heartbeat_at = last_heartbeat_at
        if firmware_version is not None:
            firmware_version = str(firmware_version).strip()
            if len(firmware_version) > 80:
                raise ValidationError({"firmware_version": "Must be at most 80 characters."})
            status_row.firmware_version = firmware_version
        if health_metadata is not None:
            status_row.health_metadata = health_metadata
        status_row.save()
        if firmware_version is not None and device.firmware_version != firmware_version:
            device.firmware_version = firmware_version
            device.save(update_fields=("firmware_version", "updated_at"))
        return status_row
