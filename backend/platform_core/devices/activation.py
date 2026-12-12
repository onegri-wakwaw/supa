"""Activate a device credential only after a verified issuance intent is bound.

The activation workflow is deliberately narrower than the low-level
``credentials.activate_device_credential`` verifier primitive: it requires the
caller to name the exact durable issuance intent that produced the credential,
re-validates the stored public certificate and chain against the pinned trust
root, re-checks that the certificate public key still matches the submitted CSR,
and compares every stored identity field before changing the credential status.

A replay of an already-active, intent-bound credential is idempotent and does not
emit a second activation audit event. Failed, expired, revoked, quarantined,
tenant-mismatched, or intent-mismatched credentials can never be activated.
"""
from __future__ import annotations

import hmac

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from ..audit.persistence import record_audit_event
from ..models import DeviceCredential, DeviceCredentialStatus, TenantStatus
from ..tenants.services import tenant_database_scope
from .enrollment import ENROLLMENT_ELIGIBLE_LIFECYCLE_STATUSES, validate_issued_certificate_profile
from .models import Device, DeviceAssignmentStatus, DeviceIssuanceIntent, EnrollmentIntentStatus
from .services import _get_active_assignment, get_assigned_device


def _matches_intent(*, credential: DeviceCredential, intent: DeviceIssuanceIntent, device_id) -> None:
    """Fail closed unless the credential is the exact verified artifact of this intent."""
    if intent.device_id != device_id or credential.device_id != device_id:
        raise ValidationError("The issuance intent and credential must reference the same device.")
    if intent.status != EnrollmentIntentStatus.BOUND:
        raise ValidationError("Only a fully bound issuance intent can activate a credential.")
    if intent.bound_credential_id != credential.id:
        raise ValidationError("The credential is not the artifact bound by this issuance intent.")
    if not hmac.compare_digest(
        str(intent.certificate_fingerprint).lower(), str(credential.certificate_fingerprint).lower()
    ):
        raise ValidationError("The credential fingerprint does not match the issuance intent.")
    if intent.certificate_serial_number != credential.certificate_serial_number:
        raise ValidationError("The credential serial number does not match the issuance intent.")
    if intent.issuer_reference != credential.issuer_reference:
        raise ValidationError("The credential issuer reference does not match the issuance intent.")
    if intent.valid_from != credential.valid_from or intent.expires_at != credential.expires_at:
        raise ValidationError("The credential validity does not match the issuance intent.")
    if intent.authorization.assignment_id is None:
        raise ValidationError("The issuance intent has no enrollment assignment.")


@transaction.atomic
def activate_issued_device_credential(
    *,
    credential_id,
    tenant,
    intent_id,
    verifier,
    actor=None,
    correlation_id=None,
    device_id=None,
):
    """Activate exactly one pending credential after full issuance re-validation."""
    if tenant.status != TenantStatus.ACTIVE:
        raise ValidationError("Credentials can only be activated for an active tenant.")
    with tenant_database_scope(tenant.id):
        # Global lock order: Device -> active Assignment -> Credential -> IssuanceIntent.
        # Assignment release/reassignment follows the same order, preventing a
        # credential/assignment lock cycle under concurrent activation.
        if device_id is None:
            candidate = (
                DeviceCredential.objects.filter(pk=credential_id)
                .values_list("device_id", flat=True)
                .first()
            )
            if candidate is None:
                raise DeviceCredential.DoesNotExist("Device credential is unavailable.")
            device_id = candidate
        try:
            device = get_assigned_device(device_id=device_id, tenant=tenant, for_update=True)
        except Device.DoesNotExist as exc:
            raise DeviceCredential.DoesNotExist(
                "Device credential is unavailable in this tenant."
            ) from exc
        if device.lifecycle_status not in ENROLLMENT_ELIGIBLE_LIFECYCLE_STATUSES:
            raise ValidationError("Credentials cannot be activated for a suspended, revoked, or retired device.")

        assignment = _get_active_assignment(device_id=device.id, tenant=tenant)
        if assignment is None or assignment.status != DeviceAssignmentStatus.ACTIVE:
            raise PermissionDenied("The credential's device is not assigned to this tenant.")

        credential = (
            DeviceCredential.objects.select_for_update(of=("self",))
            .filter(pk=credential_id, device_id=device.id)
            .first()
        )
        if credential is None:
            raise DeviceCredential.DoesNotExist(
                "Device credential is unavailable in this tenant."
            )

        if credential.status == DeviceCredentialStatus.REVOKED or credential.revoked_at is not None:
            raise ValidationError("A revoked certificate cannot be activated.")
        now = timezone.now()
        if not credential.valid_from <= now < credential.expires_at:
            raise ValidationError("Only a currently valid certificate can be activated.")
        if credential.status not in {
            DeviceCredentialStatus.PENDING,
            DeviceCredentialStatus.ACTIVE,
        }:
            raise ValidationError("Only a pending credential can be activated.")

        try:
            intent = (
                DeviceIssuanceIntent.objects.select_for_update(of=("self",))
                .select_related("authorization", "tenant")
                .get(pk=intent_id, tenant=tenant, device=device)
            )
        except DeviceIssuanceIntent.DoesNotExist as exc:
            raise DeviceIssuanceIntent.DoesNotExist(
                "Issuance intent is unavailable in this tenant for this device."
            ) from exc

        _matches_intent(credential=credential, intent=intent, device_id=device.id)
        if intent.authorization.assignment_id != assignment.id:
            raise ValidationError("The issuance intent no longer matches the active assignment.")

        if not intent.issued_certificate_pem or not intent.issued_chain_pem:
            raise ValidationError("The issuance intent has no verified public certificate material.")
        if not isinstance(intent.issued_chain_pem, list) or not 1 <= len(intent.issued_chain_pem) <= 3:
            raise ValidationError("The issuance intent has an invalid public certificate chain.")
        try:
            chain_pem = tuple(item.encode("ascii") for item in intent.issued_chain_pem)
            certificate_pem = intent.issued_certificate_pem.encode("ascii")
            csr_pem = intent.csr_pem.encode("ascii")
        except (AttributeError, UnicodeEncodeError) as exc:
            raise ValidationError("The issuance intent certificate material is not ASCII PEM.") from exc

        try:
            chain_trusted = verifier.verify_chain(certificate_pem=certificate_pem, chain_pem=chain_pem)
        except Exception as exc:  # Fail closed on malformed or unverifiable certificate material.
            raise ValidationError("The stored issuance chain could not be verified.") from exc
        if chain_trusted is not True:
            raise ValidationError("The stored issuance chain is not trusted by the pinned root.")

        try:
            _certificate, metadata = validate_issued_certificate_profile(
                csr_pem=csr_pem,
                certificate_pem=certificate_pem,
                expected_device_id=device.id,
                now=now,
            )
        except (ValidationError, ValueError) as exc:
            raise ValidationError("The stored issuance certificate is not a valid device certificate.") from exc
        if not hmac.compare_digest(
            metadata.certificate_fingerprint.lower(), credential.certificate_fingerprint.lower()
        ):
            raise ValidationError("The stored certificate fingerprint does not match the credential.")
        if metadata.certificate_serial_number != credential.certificate_serial_number:
            raise ValidationError("The stored certificate serial number does not match the credential.")
        if metadata.valid_from != credential.valid_from or metadata.expires_at != credential.expires_at:
            raise ValidationError("The stored certificate validity does not match the credential.")

        if credential.status == DeviceCredentialStatus.ACTIVE:
            # Idempotent replay: the exact intent-bound artifact is already active.
            return credential

        was_rotation = DeviceCredential.objects.filter(
            device=device,
            status=DeviceCredentialStatus.ACTIVE,
            revoked_at__isnull=True,
            expires_at__gt=now,
        ).exclude(pk=credential.pk).exists()
        credential.status = DeviceCredentialStatus.ACTIVE
        credential.save(update_fields=("status",))
        record_audit_event(
            action="device.credential.activated",
            actor=actor,
            tenant=tenant,
            resource_type="device_credential",
            resource_id=credential.id,
            metadata={
                "device_id": str(device.id),
                "intent_id": str(intent.id),
                "certificate_fingerprint": credential.certificate_fingerprint,
                "was_rotation": was_rotation,
            },
            correlation_id=correlation_id,
        )
    return credential
