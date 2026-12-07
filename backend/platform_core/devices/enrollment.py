"""Platform-authorized device enrollment and recoverable certificate issuance."""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID, SignatureAlgorithmOID
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from ..audit.persistence import record_audit_event
from ..iam.authorization import is_platform_admin
from ..models import (
    Device,
    DeviceAssignment,
    DeviceAssignmentStatus,
    DeviceEnrollmentAuthorization,
    DeviceIssuanceIntent,
    DeviceLifecycleStatus,
    EnrollmentIntentStatus,
    Tenant,
    TenantStatus,
)
from ..tenants.services import tenant_database_scope
from .credentials import attach_device_credential
from .models import validate_no_private_key_material
from .services import device_row_scope, get_assigned_device

AUTHORIZATION_LIFETIME = timedelta(minutes=15)
ISSUER_CLAIM_LEASE = timedelta(minutes=5)
MAX_CSR_BYTES = 16 * 1024
PROFILE_VERSION = "supa-device-v1"
PROFILE_VALIDITY = timedelta(days=90)


@dataclass(frozen=True)
class IssuedCertificate:
    """Public issuer response; never contains or accepts device private-key material."""

    certificate_pem: bytes
    chain_pem: tuple[bytes, ...]
    issuer_reference: str
    external_credential_reference: str = ""


@dataclass(frozen=True)
class VerifiedCertificateMetadata:
    certificate_serial_number: str
    certificate_fingerprint: str
    issuer_reference: str
    valid_from: datetime
    expires_at: datetime
    external_credential_reference: str


class ReconciliationOutcome(StrEnum):
    ISSUED = "issued"
    DEFINITIVELY_NOT_ISSUED = "definitively_not_issued"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ReconciliationResult:
    outcome: ReconciliationOutcome
    issued_certificate: IssuedCertificate | None = None


class CertificateIssuer(Protocol):
    """CA-neutral issuer contract keyed by one durable, stable request reference.

    Implementations must use this same reference for submission and reconciliation.
    DEFINITIVELY_NOT_ISSUED is a strong terminal assertion: the issuer has established
    that no certificate exists and no earlier request can still complete. If it cannot
    establish that fact, it must return UNKNOWN. Implementations must not emulate this
    contract with a blind retry of a signing request.
    """

    def issue(
        self, *, request_reference: uuid.UUID, csr_pem: bytes, profile_version: str
    ) -> IssuedCertificate: ...

    def reconcile(self, *, request_reference: uuid.UUID) -> ReconciliationResult: ...


class CertificateChainVerifier(Protocol):
    """Verify an issued leaf against externally configured, pinned trust anchors."""

    def verify_chain(self, *, certificate_pem: bytes, chain_pem: tuple[bytes, ...]) -> bool: ...


class DefinitiveIssuerRejection(Exception):
    """Issuer guarantees that the request was rejected without issuing a certificate."""


def _digest(value: str | bytes) -> str:
    raw = value.encode("utf-8") if isinstance(value, str) else value
    return hashlib.sha256(raw).hexdigest()


def _require_platform_admin(actor) -> None:
    if not actor or not actor.is_authenticated or not is_platform_admin(actor):
        raise PermissionDenied("Platform administrator permission is required.")


def _new_authorization_token(*, tenant_id, authorization_id) -> str:
    secret = secrets.token_bytes(32)
    payload = tenant_id.bytes + authorization_id.bytes + secret
    return "supa1." + base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def _parse_authorization_token(token: str) -> tuple[uuid.UUID, uuid.UUID, str]:
    try:
        prefix, encoded = token.split(".", 1)
        if prefix != "supa1" or not encoded or "=" in encoded:
            raise ValueError
        padding = "=" * (-len(encoded) % 4)
        payload = base64.b64decode(encoded + padding, altchars=b"-_", validate=True)
        if len(payload) != 64:
            raise ValueError
        canonical = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
        if not hmac.compare_digest(encoded, canonical):
            raise ValueError
        tenant_id = uuid.UUID(bytes=payload[:16])
        authorization_id = uuid.UUID(bytes=payload[16:32])
    except (ValueError, binascii.Error, AttributeError):
        raise PermissionDenied("Enrollment authorization is invalid or unavailable.") from None
    return tenant_id, authorization_id, _digest(token)


@transaction.atomic
def create_enrollment_authorization(*, actor, tenant_id, device_id, idempotency_key):
    """Issue one 15-minute authorization for an actively assigned registered device."""
    _require_platform_admin(actor)
    key = str(idempotency_key or "").strip()
    if not key or len(key) > 160:
        raise ValidationError("A non-empty Idempotency-Key of at most 160 characters is required.")
    try:
        tenant_id = uuid.UUID(str(tenant_id))
        device_id = uuid.UUID(str(device_id))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValidationError("A valid tenant and device UUID are required.") from exc

    try:
        tenant = Tenant.objects.get(pk=tenant_id, status=TenantStatus.ACTIVE)
    except Tenant.DoesNotExist as exc:
        raise Device.DoesNotExist("The assigned device is unavailable.") from exc

    with tenant_database_scope(tenant.id):
        device = get_assigned_device(device_id=device_id, tenant=tenant, for_update=True)
        if device.lifecycle_status in {DeviceLifecycleStatus.REVOKED, DeviceLifecycleStatus.RETIRED}:
            raise ValidationError("Enrollment is not allowed for a revoked or retired device.")
        assignment = DeviceAssignment.objects.select_for_update().filter(
            device=device,
            tenant=tenant,
            status=DeviceAssignmentStatus.ACTIVE,
        ).first()
        if assignment is None:
            raise PermissionDenied("An active device assignment is required.")

        authorization_id = uuid.uuid4()
        token = _new_authorization_token(tenant_id=tenant.id, authorization_id=authorization_id)
        try:
            with transaction.atomic():
                authorization = DeviceEnrollmentAuthorization.objects.create(
                    id=authorization_id,
                    tenant=tenant,
                    device=device,
                    assignment=assignment,
                    created_by=actor,
                    token_hash=_digest(token),
                    request_key_hash=_digest(key),
                    expires_at=timezone.now() + AUTHORIZATION_LIFETIME,
                )
        except IntegrityError as exc:
            raise ValidationError(
                "This authorization Idempotency-Key was already used; the token cannot be recovered."
            ) from exc
        record_audit_event(
            action="device.enrollment.authorization_issued",
            actor=actor,
            tenant=tenant,
            resource_type="device_enrollment_authorization",
            resource_id=authorization.id,
            metadata={"device_id": str(device.id), "expires_at": authorization.expires_at.isoformat()},
        )
    return authorization, token


def validate_device_csr(csr_pem: bytes, *, expected_device_id: uuid.UUID) -> x509.CertificateSigningRequest:
    """Validate the constrained SUPA request profile and proof of possession."""
    if not isinstance(csr_pem, bytes) or not csr_pem or len(csr_pem) > MAX_CSR_BYTES:
        raise ValidationError("CSR must be non-empty PEM no larger than 16 KiB.")
    begin = b"-----BEGIN CERTIFICATE REQUEST-----"
    end = b"-----END CERTIFICATE REQUEST-----"
    stripped = csr_pem.strip()
    if not stripped.startswith(begin) or not stripped.endswith(end):
        raise ValidationError("CSR must contain exactly one PEM certificate request.")
    if stripped.count(begin) != 1 or stripped.count(end) != 1:
        raise ValidationError("CSR must contain exactly one PEM certificate request.")
    try:
        csr = x509.load_pem_x509_csr(stripped)
    except ValueError as exc:
        raise ValidationError("CSR is not valid PEM/DER.") from exc
    if csr.public_bytes(serialization.Encoding.PEM).rstrip(b"\n") != stripped:
        raise ValidationError("CSR PEM must contain one canonical certificate request.")
    if not csr.is_signature_valid:
        raise ValidationError("CSR proof-of-possession signature is invalid.")
    if csr.signature_algorithm_oid != SignatureAlgorithmOID.ECDSA_WITH_SHA256:
        raise ValidationError("CSR signature must use ECDSA with SHA-256.")
    public_key = csr.public_key()
    if not isinstance(public_key, ec.EllipticCurvePublicKey) or public_key.curve.name != "secp256r1":
        raise ValidationError("CSR public key must use ECDSA P-256 / secp256r1.")
    common_names = csr.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    if (
        len(list(csr.subject)) != 1
        or len(common_names) != 1
        or common_names[0].value != str(expected_device_id)
    ):
        raise ValidationError("CSR CN must exactly match the immutable device UUID.")
    try:
        extensions = list(csr.extensions)
        san_extensions = [item for item in extensions if isinstance(item.value, x509.SubjectAlternativeName)]
    except x509.DuplicateExtension as exc:
        raise ValidationError("CSR contains duplicate extensions.") from exc
    if len(extensions) != 1 or len(san_extensions) != 1:
        raise ValidationError("CSR must contain only one SAN extension and no other extensions.")
    san = san_extensions[0].value
    uris = san.get_values_for_type(x509.UniformResourceIdentifier)
    if len(san) != 1 or uris != [f"urn:supa:device:{expected_device_id}"]:
        raise ValidationError("CSR must contain exactly the matching SUPA device URI SAN.")
    return csr


def validate_issued_certificate_profile(
    *, csr_pem: bytes, certificate_pem: bytes, expected_device_id: uuid.UUID, now=None
) -> tuple[x509.Certificate, VerifiedCertificateMetadata]:
    """Validate the issued leaf profile and exact public-key binding to the CSR."""
    csr = validate_device_csr(csr_pem, expected_device_id=expected_device_id)
    if (
        not isinstance(certificate_pem, bytes)
        or not certificate_pem.strip().startswith(b"-----BEGIN CERTIFICATE-----")
        or not certificate_pem.strip().endswith(b"-----END CERTIFICATE-----")
        or certificate_pem.count(b"-----BEGIN CERTIFICATE-----") != 1
        or certificate_pem.count(b"-----END CERTIFICATE-----") != 1
    ):
        raise ValidationError("Issuer must return exactly one PEM leaf certificate.")
    try:
        certificate = x509.load_pem_x509_certificate(certificate_pem.strip())
    except (TypeError, ValueError) as exc:
        raise ValidationError("Issuer returned an invalid leaf certificate.") from exc
    if certificate.public_bytes(serialization.Encoding.PEM).rstrip(b"\n") != certificate_pem.strip():
        raise ValidationError("Issuer leaf certificate PEM is not canonical.")

    common_names = certificate.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    if (
        len(list(certificate.subject)) != 1
        or len(common_names) != 1
        or common_names[0].value != str(expected_device_id)
    ):
        raise ValidationError("Issued certificate CN does not match the immutable device UUID.")
    try:
        extensions = list(certificate.extensions)
        expected_extension_oids = {
            x509.ExtensionOID.SUBJECT_ALTERNATIVE_NAME,
            x509.ExtensionOID.BASIC_CONSTRAINTS,
            x509.ExtensionOID.KEY_USAGE,
            x509.ExtensionOID.EXTENDED_KEY_USAGE,
        }
        if {extension.oid for extension in extensions} != expected_extension_oids:
            raise ValidationError("Issued certificate has missing or unexpected profile extensions.")
        san = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        constraints = certificate.extensions.get_extension_for_class(x509.BasicConstraints).value
        key_usage = certificate.extensions.get_extension_for_class(x509.KeyUsage).value
        extended_usage = certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    except (x509.ExtensionNotFound, x509.DuplicateExtension) as exc:
        raise ValidationError("Issued certificate has missing or duplicate profile extensions.") from exc
    uris = san.get_values_for_type(x509.UniformResourceIdentifier)
    if len(san) != 1 or uris != [f"urn:supa:device:{expected_device_id}"]:
        raise ValidationError("Issued certificate must contain exactly the matching SUPA device URI SAN.")
    if constraints.ca:
        raise ValidationError("Issued device certificate must not be a CA certificate.")
    if not key_usage.digital_signature or any((
        key_usage.content_commitment,
        key_usage.key_encipherment,
        key_usage.data_encipherment,
        key_usage.key_agreement,
        key_usage.key_cert_sign,
        key_usage.crl_sign,
    )):
        raise ValidationError("Issued certificate KeyUsage must be digitalSignature only.")
    if list(extended_usage) != [ExtendedKeyUsageOID.CLIENT_AUTH]:
        raise ValidationError("Issued certificate EKU must be clientAuth only.")
    certificate_key = certificate.public_key()
    if not isinstance(certificate_key, ec.EllipticCurvePublicKey) or certificate_key.curve.name != "secp256r1":
        raise ValidationError("Issued certificate public key must use ECDSA P-256.")
    csr_key_der = csr.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    certificate_key_der = certificate_key.public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    if not hmac.compare_digest(csr_key_der, certificate_key_der):
        raise ValidationError("Issued certificate public key does not match the submitted CSR.")
    if certificate.signature_algorithm_oid != SignatureAlgorithmOID.ECDSA_WITH_SHA256:
        raise ValidationError("Issued certificate signature must use ECDSA with SHA-256.")
    now = now or timezone.now()
    valid_from = certificate.not_valid_before_utc
    expires_at = certificate.not_valid_after_utc
    lifetime = expires_at - valid_from
    if not (timedelta(0) < lifetime <= PROFILE_VALIDITY):
        raise ValidationError("Issued certificate validity must be positive and no longer than 90 days.")
    if valid_from > now or expires_at <= now:
        raise ValidationError("Issued certificate is not currently valid.")
    fingerprint = certificate.fingerprint(hashes.SHA256()).hex()
    return certificate, VerifiedCertificateMetadata(
        certificate_serial_number=str(certificate.serial_number),
        certificate_fingerprint=fingerprint,
        issuer_reference="",
        valid_from=valid_from,
        expires_at=expires_at,
        external_credential_reference="",
    )


@transaction.atomic
def submit_enrollment_csr(*, token, idempotency_key, csr_pem):
    """Consume a valid enrollment authorization once and create a durable intent."""
    if not isinstance(token, str) or len(token) > 256:
        raise PermissionDenied("Enrollment authorization is invalid or unavailable.")
    tenant_id, authorization_id, supplied_hash = _parse_authorization_token(token)
    key = str(idempotency_key or "").strip()
    if not key or len(key) > 160:
        raise ValidationError("A non-empty Idempotency-Key of at most 160 characters is required.")
    if isinstance(csr_pem, str):
        try:
            csr_bytes = csr_pem.encode("ascii")
        except UnicodeEncodeError as exc:
            raise ValidationError("CSR must be ASCII PEM.") from exc
    elif isinstance(csr_pem, bytes):
        csr_bytes = csr_pem
    else:
        raise ValidationError("CSR must be ASCII PEM.")

    with tenant_database_scope(tenant_id):
        try:
            authorization = DeviceEnrollmentAuthorization.objects.select_for_update().select_related(
                "device", "assignment", "tenant", "created_by"
            ).get(pk=authorization_id)
        except DeviceEnrollmentAuthorization.DoesNotExist as exc:
            raise PermissionDenied("Enrollment authorization is invalid or unavailable.") from exc
        if not hmac.compare_digest(authorization.token_hash, supplied_hash):
            raise PermissionDenied("Enrollment authorization is invalid or unavailable.")
        csr_hash = _digest(csr_bytes)
        key_hash = _digest(key)

        if authorization.consumed_at is not None:
            try:
                existing = DeviceIssuanceIntent.objects.get(authorization=authorization)
            except DeviceIssuanceIntent.DoesNotExist as exc:
                raise PermissionDenied("Enrollment authorization has already been consumed.") from exc
            with device_row_scope(authorization.device_id):
                device = Device.objects.select_for_update().filter(pk=authorization.device_id).first()
            assignment_is_current = DeviceAssignment.objects.select_for_update().filter(
                pk=authorization.assignment_id,
                device_id=authorization.device_id,
                tenant_id=tenant_id,
                status=DeviceAssignmentStatus.ACTIVE,
            ).first() is not None
            if (
                assignment_is_current
                and device is not None
                and device.lifecycle_status not in {DeviceLifecycleStatus.REVOKED, DeviceLifecycleStatus.RETIRED}
                and existing.idempotency_key_hash == key_hash
                and hmac.compare_digest(existing.csr_sha256, csr_hash)
            ):
                return existing, False
            raise PermissionDenied("Enrollment authorization has already been consumed.")

        now = timezone.now()
        if authorization.expires_at <= now:
            raise PermissionDenied("Enrollment authorization is invalid or unavailable.")
        device = get_assigned_device(
            device_id=authorization.device_id,
            tenant=authorization.tenant,
            for_update=True,
        )
        assignment = DeviceAssignment.objects.select_for_update().filter(
            pk=authorization.assignment_id,
            device_id=device.id,
            tenant_id=tenant_id,
            status=DeviceAssignmentStatus.ACTIVE,
        ).first()
        if assignment is None:
            raise PermissionDenied("Enrollment authorization is no longer valid for this assignment.")
        if device.lifecycle_status in {DeviceLifecycleStatus.REVOKED, DeviceLifecycleStatus.RETIRED}:
            raise PermissionDenied("Enrollment authorization is no longer valid for this device.")
        validate_device_csr(csr_bytes, expected_device_id=device.id)

        conflict = DeviceIssuanceIntent.objects.filter(
            tenant_id=tenant_id, idempotency_key_hash=key_hash
        ).first()
        if conflict is not None:
            if conflict.authorization_id == authorization.id and hmac.compare_digest(
                conflict.csr_sha256, csr_hash
            ):
                authorization.consumed_at = now
                authorization.save(update_fields=("consumed_at",))
                return conflict, False
            raise ValidationError("Idempotency-Key was already used for a different enrollment request.")

        try:
            with transaction.atomic():
                intent = DeviceIssuanceIntent.objects.create(
                    tenant=authorization.tenant,
                    device=authorization.device,
                    authorization=authorization,
                    idempotency_key_hash=key_hash,
                    csr_pem=csr_bytes.decode("ascii"),
                    csr_sha256=csr_hash,
                    profile_version=PROFILE_VERSION,
                )
        except IntegrityError as exc:
            raise ValidationError("Enrollment request conflicts with an existing issuance intent.") from exc
        authorization.consumed_at = now
        authorization.save(update_fields=("consumed_at",))
        record_audit_event(
            action="device.enrollment.submitted",
            actor=authorization.created_by,
            tenant=authorization.tenant,
            resource_type="device_issuance_intent",
            resource_id=intent.id,
            metadata={"device_id": str(device.id), "csr_sha256": csr_hash},
        )
        return intent, True


def _record_intent_event(*, intent, action, metadata=None):
    record_audit_event(
        action=action,
        actor=intent.authorization.created_by,
        tenant=intent.tenant,
        resource_type="device_issuance_intent",
        resource_id=intent.id,
        metadata={"device_id": str(intent.device_id), **(metadata or {})},
    )


@transaction.atomic
def _claim_intent(*, tenant_id, intent_id, now):
    with tenant_database_scope(tenant_id):
        try:
            intent = DeviceIssuanceIntent.objects.select_for_update().select_related(
                "authorization", "tenant"
            ).get(pk=intent_id)
        except DeviceIssuanceIntent.DoesNotExist as exc:
            raise DeviceIssuanceIntent.DoesNotExist("Issuance intent is unavailable in this tenant.") from exc

        if intent.status in {
            EnrollmentIntentStatus.BOUND,
            EnrollmentIntentStatus.REJECTED,
            EnrollmentIntentStatus.QUARANTINED,
        }:
            return "terminal", intent, None
        if intent.status == EnrollmentIntentStatus.ISSUED:
            return "bind", intent, None
        if intent.status in {EnrollmentIntentStatus.SUBMITTING, EnrollmentIntentStatus.UNKNOWN}:
            if intent.lease_expires_at and intent.lease_expires_at > now:
                return "in_progress", intent, None
            if intent.status == EnrollmentIntentStatus.SUBMITTING:
                intent.status = EnrollmentIntentStatus.UNKNOWN
        if intent.status not in {EnrollmentIntentStatus.READY, EnrollmentIntentStatus.UNKNOWN}:
            return "terminal", intent, None

        mode = "submit" if intent.status == EnrollmentIntentStatus.READY else "reconcile"
        with device_row_scope(intent.device_id):
            device = Device.objects.select_for_update().get(pk=intent.device_id)
        if mode == "submit":
            assignment_is_current = DeviceAssignment.objects.filter(
                pk=intent.authorization.assignment_id,
                device_id=intent.device_id,
                tenant_id=tenant_id,
                status=DeviceAssignmentStatus.ACTIVE,
            ).exists()
            if not assignment_is_current or device.lifecycle_status in {
                DeviceLifecycleStatus.REVOKED,
                DeviceLifecycleStatus.RETIRED,
            }:
                intent.status = EnrollmentIntentStatus.REJECTED
                intent.last_error_code = "assignment_or_device_state_changed"
                intent.claim_token = None
                intent.lease_expires_at = None
                intent.save(update_fields=(
                    "status", "last_error_code", "claim_token", "lease_expires_at", "updated_at"
                ))
                _record_intent_event(
                    intent=intent,
                    action="device.enrollment.rejected",
                    metadata={"reason": intent.last_error_code},
                )
                return "terminal", intent, None

        claim_token = uuid.uuid4()
        intent.claim_token = claim_token
        intent.lease_expires_at = now + ISSUER_CLAIM_LEASE
        intent.attempt_started_at = now
        if mode == "submit":
            intent.status = EnrollmentIntentStatus.SUBMITTING
            intent.attempts += 1
            intent.save(update_fields=(
                "status", "attempts", "claim_token", "lease_expires_at", "attempt_started_at", "updated_at"
            ))
            _record_intent_event(
                intent=intent,
                action="device.enrollment.issuance_started",
                metadata={"attempt": intent.attempts},
            )
        else:
            intent.save(update_fields=("status", "claim_token", "lease_expires_at", "attempt_started_at", "updated_at"))
        return mode, intent, claim_token


def _finish_unknown(*, tenant_id, intent_id, claim_token, error_code):
    with transaction.atomic(), tenant_database_scope(tenant_id):
        intent = DeviceIssuanceIntent.objects.select_for_update().select_related(
            "authorization", "tenant"
        ).get(pk=intent_id)
        if intent.claim_token != claim_token:
            return intent
        intent.status = EnrollmentIntentStatus.UNKNOWN
        intent.last_error_code = error_code[:64]
        intent.claim_token = None
        intent.lease_expires_at = None
        intent.save(update_fields=(
            "status", "last_error_code", "claim_token", "lease_expires_at", "updated_at"
        ))
        _record_intent_event(
            intent=intent,
            action="device.enrollment.issuance_unknown",
            metadata={"error_code": intent.last_error_code},
        )
        return intent


def _finish_rejected(*, tenant_id, intent_id, claim_token, error_code):
    with transaction.atomic(), tenant_database_scope(tenant_id):
        intent = DeviceIssuanceIntent.objects.select_for_update().select_related(
            "authorization", "tenant"
        ).get(pk=intent_id)
        if intent.claim_token != claim_token:
            return intent
        intent.status = EnrollmentIntentStatus.REJECTED
        intent.last_error_code = error_code[:64]
        intent.claim_token = None
        intent.lease_expires_at = None
        intent.save(update_fields=(
            "status", "last_error_code", "claim_token", "lease_expires_at", "updated_at"
        ))
        _record_intent_event(
            intent=intent,
            action="device.enrollment.rejected",
            metadata={"reason": intent.last_error_code},
        )
        return intent


def _finish_not_issued(*, tenant_id, intent_id, claim_token):
    with transaction.atomic(), tenant_database_scope(tenant_id):
        intent = DeviceIssuanceIntent.objects.select_for_update().select_related(
            "authorization", "tenant"
        ).get(pk=intent_id)
        if intent.claim_token != claim_token:
            return intent
        intent.status = EnrollmentIntentStatus.READY
        intent.last_error_code = "authoritatively_not_issued"
        intent.claim_token = None
        intent.lease_expires_at = None
        intent.save(update_fields=(
            "status", "last_error_code", "claim_token", "lease_expires_at", "updated_at"
        ))
        _record_intent_event(
            intent=intent,
            action="device.enrollment.reconciled_not_issued",
            metadata={"retry_permitted": True},
        )
        return intent


def _quarantine(*, tenant_id, intent_id, claim_token=None, reason):
    with transaction.atomic(), tenant_database_scope(tenant_id):
        intent = DeviceIssuanceIntent.objects.select_for_update().select_related(
            "authorization", "tenant"
        ).get(pk=intent_id)
        if claim_token is not None and intent.claim_token != claim_token:
            return intent
        intent.status = EnrollmentIntentStatus.QUARANTINED
        intent.last_error_code = reason[:64]
        intent.claim_token = None
        intent.lease_expires_at = None
        intent.save(update_fields=(
            "status", "last_error_code", "claim_token", "lease_expires_at", "updated_at"
        ))
        _record_intent_event(
            intent=intent,
            action="device.enrollment.quarantined",
            metadata={"reason": intent.last_error_code},
        )
        return intent


def _store_verified_issuance(*, tenant_id, intent_id, claim_token, issued, verifier):
    with transaction.atomic(), tenant_database_scope(tenant_id):
        intent = DeviceIssuanceIntent.objects.get(pk=intent_id)
        if intent.claim_token != claim_token:
            return intent

    try:
        validate_no_private_key_material(
            {
                "issuer_reference": issued.issuer_reference,
                "external_credential_reference": issued.external_credential_reference,
            }
        )
        if not issued.issuer_reference or len(issued.issuer_reference) > 512:
            raise ValidationError("Issuer reference is invalid.")
        if len(issued.external_credential_reference) > 512:
            raise ValidationError("External credential reference is too long.")
        if (
            not isinstance(issued.certificate_pem, bytes)
            or not issued.certificate_pem
            or len(issued.certificate_pem) > 256 * 1024
        ):
            raise ValidationError("Issuer response did not include a bounded public leaf certificate.")
        if (
            not isinstance(issued.chain_pem, tuple)
            or not 1 <= len(issued.chain_pem) <= 5
            or any(not isinstance(item, bytes) or not item for item in issued.chain_pem)
            or sum(len(item) for item in issued.chain_pem) > 256 * 1024
        ):
            raise ValidationError("Issuer response certificate chain is invalid or too large.")
        if verifier.verify_chain(
            certificate_pem=issued.certificate_pem,
            chain_pem=issued.chain_pem,
        ) is not True:
            raise ValidationError("Issuer certificate chain is not trusted.")
        _certificate, metadata = validate_issued_certificate_profile(
            csr_pem=intent.csr_pem.encode("ascii"),
            certificate_pem=issued.certificate_pem,
            expected_device_id=intent.device_id,
        )
        metadata = VerifiedCertificateMetadata(
            certificate_serial_number=metadata.certificate_serial_number,
            certificate_fingerprint=metadata.certificate_fingerprint,
            issuer_reference=issued.issuer_reference,
            valid_from=metadata.valid_from,
            expires_at=metadata.expires_at,
            external_credential_reference=issued.external_credential_reference,
        )
    except Exception:
        _quarantine(
            tenant_id=tenant_id,
            intent_id=intent_id,
            claim_token=claim_token,
            reason="issued_certificate_validation_failed",
        )
        with transaction.atomic(), tenant_database_scope(tenant_id):
            return DeviceIssuanceIntent.objects.get(pk=intent_id)

    with transaction.atomic(), tenant_database_scope(tenant_id):
        intent = DeviceIssuanceIntent.objects.select_for_update().select_related(
            "authorization", "tenant"
        ).get(pk=intent_id)
        if intent.claim_token != claim_token:
            return intent
        intent.status = EnrollmentIntentStatus.ISSUED
        intent.issuer_reference = metadata.issuer_reference
        intent.certificate_serial_number = metadata.certificate_serial_number
        intent.certificate_fingerprint = metadata.certificate_fingerprint
        intent.valid_from = metadata.valid_from
        intent.expires_at = metadata.expires_at
        intent.external_credential_reference = metadata.external_credential_reference
        intent.issued_at = timezone.now()
        intent.last_error_code = ""
        intent.claim_token = None
        intent.lease_expires_at = None
        intent.save(update_fields=(
            "status", "issuer_reference", "certificate_serial_number", "certificate_fingerprint",
            "valid_from", "expires_at", "external_credential_reference", "issued_at", "last_error_code",
            "claim_token", "lease_expires_at", "updated_at",
        ))
        _record_intent_event(
            intent=intent,
            action="device.enrollment.issued",
            metadata={
                "certificate_fingerprint": metadata.certificate_fingerprint,
                "certificate_serial_number": metadata.certificate_serial_number,
                "issuer_reference": metadata.issuer_reference,
            },
        )
        return intent


@transaction.atomic
def _bind_issued_intent(*, tenant_id, intent_id):
    with tenant_database_scope(tenant_id):
        try:
            intent = DeviceIssuanceIntent.objects.select_for_update().select_related(
                "authorization__created_by", "tenant"
            ).get(pk=intent_id)
        except DeviceIssuanceIntent.DoesNotExist as exc:
            raise DeviceIssuanceIntent.DoesNotExist("Issuance intent is unavailable in this tenant.") from exc
        if intent.status == EnrollmentIntentStatus.BOUND:
            return intent
        if intent.status != EnrollmentIntentStatus.ISSUED:
            return intent
        with device_row_scope(intent.device_id):
            device = Device.objects.select_for_update().get(pk=intent.device_id)
        current_assignment = DeviceAssignment.objects.select_for_update().filter(
            pk=intent.authorization.assignment_id,
            device_id=intent.device_id,
            tenant_id=tenant_id,
            status=DeviceAssignmentStatus.ACTIVE,
        ).first() is not None
        if (
            not current_assignment
            or device.lifecycle_status in {DeviceLifecycleStatus.REVOKED, DeviceLifecycleStatus.RETIRED}
        ):
            intent.status = EnrollmentIntentStatus.QUARANTINED
            intent.last_error_code = "assignment_or_device_state_changed_before_binding"
            intent.save(update_fields=("status", "last_error_code", "updated_at"))
            _record_intent_event(
                intent=intent,
                action="device.enrollment.quarantined",
                metadata={"reason": intent.last_error_code},
            )
            return intent
        actor = intent.authorization.created_by
        if actor is None:
            intent.status = EnrollmentIntentStatus.QUARANTINED
            intent.last_error_code = "authorization_actor_unavailable"
            intent.save(update_fields=("status", "last_error_code", "updated_at"))
            _record_intent_event(
                intent=intent,
                action="device.enrollment.quarantined",
                metadata={"reason": intent.last_error_code},
            )
            return intent
        try:
            credential = attach_device_credential(
                actor=actor,
                tenant=intent.tenant,
                device_id=intent.device_id,
                certificate_serial_number=intent.certificate_serial_number,
                certificate_fingerprint=intent.certificate_fingerprint,
                issuer_reference=intent.issuer_reference,
                valid_from=intent.valid_from,
                expires_at=intent.expires_at,
                external_credential_reference=intent.external_credential_reference,
            )
        except (ValidationError, PermissionDenied):
            intent.status = EnrollmentIntentStatus.QUARANTINED
            intent.last_error_code = "credential_binding_failed"
            intent.save(update_fields=("status", "last_error_code", "updated_at"))
            _record_intent_event(
                intent=intent,
                action="device.enrollment.quarantined",
                metadata={"reason": intent.last_error_code},
            )
            return intent

        if credential.status != "pending":
            intent.status = EnrollmentIntentStatus.QUARANTINED
            intent.last_error_code = "credential_not_pending"
            intent.save(update_fields=("status", "last_error_code", "updated_at"))
            _record_intent_event(
                intent=intent,
                action="device.enrollment.quarantined",
                metadata={"reason": intent.last_error_code},
            )
            return intent
        intent.bound_credential = credential
        intent.status = EnrollmentIntentStatus.BOUND
        intent.last_error_code = ""
        intent.save(update_fields=(
            "bound_credential", "status", "last_error_code", "updated_at"
        ))
        _record_intent_event(
            intent=intent,
            action="device.enrollment.completed",
            metadata={"credential_id": str(credential.id), "credential_status": credential.status},
        )
        return intent


@transaction.atomic
def get_issuance_intent(*, tenant_id, intent_id):
    """Return one redacted issuance status within an explicitly bound tenant."""
    try:
        tenant_id = uuid.UUID(str(tenant_id))
        intent_id = uuid.UUID(str(intent_id))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValidationError("Valid tenant and issuance intent UUIDs are required.") from exc
    with tenant_database_scope(tenant_id):
        try:
            return DeviceIssuanceIntent.objects.get(pk=intent_id)
        except DeviceIssuanceIntent.DoesNotExist as exc:
            raise DeviceIssuanceIntent.DoesNotExist("Issuance intent is unavailable in this tenant.") from exc


def process_issuance_intent(*, tenant_id, intent_id, issuer: CertificateIssuer, verifier: CertificateChainVerifier):
    """Submit once, reconcile ambiguous outcomes, and bind verified metadata idempotently.

    The external adapter call occurs outside a database transaction. The durable
    claim lease prevents concurrent submission; expired/unknown attempts are looked
    up using the same request reference before any resubmission is permitted.
    """
    try:
        tenant_id = uuid.UUID(str(tenant_id))
        intent_id = uuid.UUID(str(intent_id))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValidationError("Valid tenant and issuance intent UUIDs are required.") from exc
    now = timezone.now()
    mode, intent, claim_token = _claim_intent(tenant_id=tenant_id, intent_id=intent_id, now=now)
    if mode == "bind":
        return _bind_issued_intent(tenant_id=tenant_id, intent_id=intent_id)
    if mode in {"terminal", "in_progress"}:
        return intent

    try:
        if mode == "submit":
            issued = issuer.issue(
                request_reference=intent.issuer_request_reference,
                csr_pem=intent.csr_pem.encode("ascii"),
                profile_version=intent.profile_version,
            )
        else:
            reconciliation = issuer.reconcile(request_reference=intent.issuer_request_reference)
            if (
                not isinstance(reconciliation, ReconciliationResult)
                or not isinstance(reconciliation.outcome, ReconciliationOutcome)
            ):
                return _finish_unknown(
                    tenant_id=tenant_id,
                    intent_id=intent_id,
                    claim_token=claim_token,
                    error_code="invalid_reconciliation_response",
                )
            if reconciliation.outcome == ReconciliationOutcome.UNKNOWN:
                return _finish_unknown(
                    tenant_id=tenant_id,
                    intent_id=intent_id,
                    claim_token=claim_token,
                    error_code="issuer_lookup_ambiguous",
                )
            if reconciliation.outcome == ReconciliationOutcome.DEFINITIVELY_NOT_ISSUED:
                if reconciliation.issued_certificate is not None:
                    return _quarantine(
                        tenant_id=tenant_id,
                        intent_id=intent_id,
                        claim_token=claim_token,
                        reason="inconsistent_reconciliation_response",
                    )
                return _finish_not_issued(
                    tenant_id=tenant_id,
                    intent_id=intent_id,
                    claim_token=claim_token,
                )
            if reconciliation.issued_certificate is None:
                return _quarantine(
                    tenant_id=tenant_id,
                    intent_id=intent_id,
                    claim_token=claim_token,
                    reason="missing_reconciled_certificate",
                )
            issued = reconciliation.issued_certificate
    except DefinitiveIssuerRejection:
        if mode == "submit":
            return _finish_rejected(
                tenant_id=tenant_id,
                intent_id=intent_id,
                claim_token=claim_token,
                error_code="issuer_definitively_rejected",
            )
        return _finish_unknown(
            tenant_id=tenant_id,
            intent_id=intent_id,
            claim_token=claim_token,
            error_code="issuer_reconciliation_failed",
        )
    except Exception:
        return _finish_unknown(
            tenant_id=tenant_id,
            intent_id=intent_id,
            claim_token=claim_token,
            error_code="issuer_transport_or_internal_error",
        )

    _store_verified_issuance(
        tenant_id=tenant_id,
        intent_id=intent_id,
        claim_token=claim_token,
        issued=issued,
        verifier=verifier,
    )
    return _bind_issued_intent(tenant_id=tenant_id, intent_id=intent_id)
