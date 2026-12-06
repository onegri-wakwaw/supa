from dataclasses import dataclass
from typing import Protocol

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from ..audit.persistence import record_audit_event
from ..models import (
    DeviceAssignmentStatus,
    DeviceCredential,
    DeviceCredentialStatus,
    DeviceLifecycleStatus,
    Tenant,
)
from ..tenants.services import tenant_database_scope
from .models import DeviceAssignment, validate_no_private_key_material
from .services import _get_active_assignment, _require_tenant_device_admin, get_assigned_device


class DeviceCertificateVerifier(Protocol):
    """Trusted CA/provisioning adapter boundary; no verifier is implemented in M5.1."""

    def verify_device_certificate(self, *, certificate_metadata: dict) -> bool: ...


@dataclass(frozen=True)
class DevicePrincipal:
    """Machine identity resolved from a certificate verified by the transport layer."""

    device_id: str
    device_identifier: str
    tenant_id: str
    certificate_fingerprint: str


def _validate_credential_values(*, certificate_serial_number, certificate_fingerprint,
                                issuer_reference, valid_from, expires_at):
    serial = str(certificate_serial_number).strip()
    fingerprint = str(certificate_fingerprint).strip().lower()
    issuer = str(issuer_reference).strip()
    if not serial or len(serial) > 160:
        raise ValidationError({"certificate_serial_number": "A non-empty certificate serial is required."})
    if len(fingerprint) != 64 or any(char not in "0123456789abcdef" for char in fingerprint):
        raise ValidationError({"certificate_fingerprint": "Use a 64-character SHA-256 fingerprint."})
    if not issuer or len(issuer) > 512:
        raise ValidationError({"issuer_reference": "A non-empty issuer reference is required."})
    if expires_at <= valid_from:
        raise ValidationError({"expires_at": "Must be later than valid_from."})
    return serial, fingerprint, issuer


@transaction.atomic
def attach_device_credential(
    *, actor, tenant, device_id, certificate_serial_number, certificate_fingerprint,
    issuer_reference, valid_from, expires_at, external_credential_reference="", correlation_id=None,
):
    """Attach unverified certificate metadata; only the trusted verifier can activate it."""
    _require_tenant_device_admin(actor=actor, tenant=tenant)
    serial, fingerprint, issuer = _validate_credential_values(
        certificate_serial_number=certificate_serial_number,
        certificate_fingerprint=certificate_fingerprint,
        issuer_reference=issuer_reference,
        valid_from=valid_from,
        expires_at=expires_at,
    )
    validate_no_private_key_material(
        {
            "certificate_serial_number": serial,
            "certificate_fingerprint": fingerprint,
            "issuer_reference": issuer,
            "external_credential_reference": external_credential_reference,
        }
    )
    with tenant_database_scope(tenant.id):
        device = get_assigned_device(device_id=device_id, tenant=tenant, for_update=True)
        if device.lifecycle_status in {DeviceLifecycleStatus.REVOKED, DeviceLifecycleStatus.RETIRED}:
            raise ValidationError("Credentials cannot be added to revoked or retired devices.")
        try:
            with transaction.atomic():
                credential = DeviceCredential.objects.create(
                    device=device,
                    credential_type="mtls_certificate",
                    certificate_serial_number=serial,
                    certificate_fingerprint=fingerprint,
                    issuer_reference=issuer,
                    valid_from=valid_from,
                    expires_at=expires_at,
                    status=DeviceCredentialStatus.PENDING,
                    external_credential_reference=str(external_credential_reference).strip(),
                )
        except IntegrityError as exc:
            raise ValidationError("The certificate fingerprint or issuer/serial is already registered.") from exc
        record_audit_event(
            action="device.credential.registered",
            actor=actor,
            tenant=tenant,
            resource_type="device_credential",
            resource_id=credential.id,
            metadata={"device_id": str(device.id), "credential_status": credential.status},
            correlation_id=correlation_id,
        )
    return credential


@transaction.atomic
def activate_device_credential(
    *, credential_id, tenant, verifier: DeviceCertificateVerifier, actor=None, correlation_id=None,
):
    """Mark metadata active only after an M5.2 trusted certificate verifier accepts it."""
    with tenant_database_scope(tenant.id):
        try:
            credential = DeviceCredential.objects.select_for_update().select_related("device").get(
                pk=credential_id
            )
        except DeviceCredential.DoesNotExist as exc:
            raise DeviceCredential.DoesNotExist("Device credential is unavailable in this tenant.") from exc
        device = credential.device
        if device.lifecycle_status in {DeviceLifecycleStatus.REVOKED, DeviceLifecycleStatus.RETIRED}:
            raise ValidationError("Credentials cannot be activated for revoked or retired devices.")
        assignment = _get_active_assignment(device_id=device.id, tenant=tenant)
        if assignment is None:
            raise PermissionDenied("The credential's device is not assigned to this tenant.")
        if credential.status == DeviceCredentialStatus.REVOKED or credential.revoked_at is not None:
            raise ValidationError("A revoked certificate cannot be activated.")
        now = timezone.now()
        if not credential.valid_from <= now < credential.expires_at:
            raise ValidationError("Only a currently valid certificate can be activated.")

        certificate_metadata = {
            "certificate_serial_number": credential.certificate_serial_number,
            "certificate_fingerprint": credential.certificate_fingerprint,
            "issuer_reference": credential.issuer_reference,
            "valid_from": credential.valid_from,
            "expires_at": credential.expires_at,
        }
        if not verifier.verify_device_certificate(certificate_metadata=certificate_metadata):
            raise ValidationError("The configured certificate verifier rejected this certificate.")

        was_rotation = DeviceCredential.objects.filter(
            device=device,
            status=DeviceCredentialStatus.ACTIVE,
            revoked_at__isnull=True,
            expires_at__gt=now,
        ).exclude(pk=credential.pk).exists()
        credential.status = DeviceCredentialStatus.ACTIVE
        credential.save(update_fields=("status",))
        record_audit_event(
            action="device.credential.rotated" if was_rotation else "device.credential.issued",
            actor=actor,
            tenant=tenant,
            resource_type="device_credential",
            resource_id=credential.id,
            metadata={"device_id": str(device.id), "certificate_fingerprint": credential.certificate_fingerprint},
            correlation_id=correlation_id,
        )
    return credential


@transaction.atomic
def revoke_device_credential(*, actor, tenant, device_id, credential_id, correlation_id=None):
    _require_tenant_device_admin(actor=actor, tenant=tenant)
    with tenant_database_scope(tenant.id):
        device = get_assigned_device(device_id=device_id, tenant=tenant, for_update=True)
        try:
            credential = DeviceCredential.objects.select_for_update().get(
                pk=credential_id,
                device=device,
            )
        except DeviceCredential.DoesNotExist as exc:
            raise DeviceCredential.DoesNotExist("Credential does not belong to this assigned device.") from exc
        if credential.status == DeviceCredentialStatus.REVOKED:
            raise ValidationError("The credential has already been revoked.")
        credential.status = DeviceCredentialStatus.REVOKED
        credential.revoked_at = timezone.now()
        credential.save(update_fields=("status", "revoked_at"))
        record_audit_event(
            action="device.credential.revoked",
            actor=actor,
            tenant=tenant,
            resource_type="device_credential",
            resource_id=credential.id,
            metadata={"device_id": str(device.id), "certificate_fingerprint": credential.certificate_fingerprint},
            correlation_id=correlation_id,
        )
        if (
            device.lifecycle_status == DeviceLifecycleStatus.ACTIVE
            and not DeviceCredential.objects.filter(
                device=device,
                status=DeviceCredentialStatus.ACTIVE,
                revoked_at__isnull=True,
                valid_from__lte=timezone.now(),
                expires_at__gt=timezone.now(),
            ).exists()
        ):
            device.lifecycle_status = DeviceLifecycleStatus.SUSPENDED
            device.save(update_fields=("lifecycle_status", "updated_at"))
            record_audit_event(
                action="device.suspended",
                actor=actor,
                tenant=tenant,
                resource_type="device",
                resource_id=device.id,
                metadata={"reason": "no_valid_certificate"},
                correlation_id=correlation_id,
            )
    return credential


@transaction.atomic
def resolve_mtls_device_principal(*, certificate_fingerprint, requested_tenant_id):
    """Resolve a verified mTLS fingerprint against the current tenant assignment.

    Call only after the MQTT/HTTPS transport has cryptographically verified the peer
    certificate. The tenant identifier is an untrusted selector and must be checked
    against the active registry assignment here; it is never taken from a payload.
    """
    fingerprint = str(certificate_fingerprint).strip().lower()
    if len(fingerprint) != 64 or any(char not in "0123456789abcdef" for char in fingerprint):
        raise PermissionDenied("The client certificate identity is invalid.")
    try:
        tenant = Tenant.objects.get(pk=requested_tenant_id)
    except Tenant.DoesNotExist as exc:
        raise PermissionDenied("The device tenant is unavailable.") from exc

    with tenant_database_scope(tenant.id):
        credential = (
            DeviceCredential.objects.select_related("device")
            .filter(certificate_fingerprint=fingerprint)
            .first()
        )
        now = timezone.now()
        if credential is None or not credential.is_valid_at(now):
            raise PermissionDenied("The device certificate is not active and valid.")
        device = credential.device
        if device.lifecycle_status != DeviceLifecycleStatus.ACTIVE:
            raise PermissionDenied("The device lifecycle does not permit authentication.")
        assignment = DeviceAssignment.objects.filter(
            device=device,
            tenant=tenant,
            status=DeviceAssignmentStatus.ACTIVE,
        ).first()
        if assignment is None:
            raise PermissionDenied("The device is not actively assigned to this tenant.")
        return DevicePrincipal(
            device_id=str(device.id),
            device_identifier=device.device_identifier,
            tenant_id=str(tenant.id),
            certificate_fingerprint=credential.certificate_fingerprint,
        )
