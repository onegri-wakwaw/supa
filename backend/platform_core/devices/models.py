import re
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models

from ..models.tenants import Tenant


class DeviceLifecycleStatus(models.TextChoices):
    PENDING_REGISTRATION = "pending_registration", "Pending registration"
    PROVISIONING = "provisioning", "Provisioning"
    ACTIVE = "active", "Active"
    SUSPENDED = "suspended", "Suspended"
    REVOKED = "revoked", "Revoked"
    RETIRED = "retired", "Retired"


class DeviceAssignmentStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    RELEASED = "released", "Released"


class DeviceCredentialStatus(models.TextChoices):
    PENDING = "pending", "Pending verification"
    ACTIVE = "active", "Active"
    REVOKED = "revoked", "Revoked"


class DeviceConnectionState(models.TextChoices):
    UNKNOWN = "unknown", "Unknown"
    CONNECTED = "connected", "Connected"
    DISCONNECTED = "disconnected", "Disconnected"


class EnrollmentIntentStatus(models.TextChoices):
    READY = "ready", "Ready to submit"
    SUBMITTING = "submitting", "Submission in progress"
    UNKNOWN = "unknown", "Issuer outcome unknown"
    ISSUED = "issued", "Verified certificate issued but not bound"
    BOUND = "bound", "Credential metadata bound"
    REVOCATION_PENDING = "revocation_pending", "Revocation requested or pending"
    REVOCATION_UNKNOWN = "revocation_unknown", "Revocation outcome unknown"
    REVOKED = "revoked", "Revocation authoritatively confirmed"
    REJECTED = "rejected", "Issuance definitively rejected"
    QUARANTINED = "quarantined", "Requires operator reconciliation"


def validate_json_object(value):
    if not isinstance(value, dict):
        raise ValidationError("A JSON object is required.")
    _reject_private_key_material(value)


def _reject_private_key_material(value):
    if isinstance(value, dict):
        for key, nested_value in value.items():
            normalized_key = re.sub(r"[^a-z0-9]", "", str(key).lower())
            if "privatekey" in normalized_key:
                raise ValidationError("Private key material must never be stored in SUPA.")
            _reject_private_key_material(nested_value)
    elif isinstance(value, list):
        for nested_value in value:
            _reject_private_key_material(nested_value)
    elif isinstance(value, str) and re.search(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----", value):
        raise ValidationError("Private key material must never be stored in SUPA.")


def validate_no_private_key_material(value):
    _reject_private_key_material(value)


def validate_public_certificate_pem(value):
    if not isinstance(value, str) or len(value.encode("utf-8")) > 128 * 1024:
        raise ValidationError("Certificate PEM must be text no larger than 128 KiB.")
    if value and (
        not value.startswith("-----BEGIN CERTIFICATE-----\n")
        or not value.rstrip().endswith("-----END CERTIFICATE-----")
        or value.count("-----BEGIN CERTIFICATE-----") != 1
        or value.count("-----END CERTIFICATE-----") != 1
    ):
        raise ValidationError("Exactly one public certificate PEM is required.")
    validate_no_private_key_material({"certificate_pem": value})


def validate_public_certificate_chain(value):
    if not isinstance(value, list) or len(value) > 5:
        raise ValidationError("Certificate chain must be a list of at most five certificates.")
    if sum(len(item.encode("utf-8")) for item in value if isinstance(item, str)) > 256 * 1024:
        raise ValidationError("Certificate chain exceeds 256 KiB.")
    for certificate_pem in value:
        validate_public_certificate_pem(certificate_pem)


class Device(models.Model):
    """Platform-scoped machine identity; tenant ownership lives in DeviceAssignment."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device_identifier = models.CharField(max_length=160, unique=True)
    device_type = models.CharField(max_length=80)
    manufacturer = models.CharField(max_length=120, blank=True)
    model = models.CharField(max_length=120, blank=True)
    serial_number = models.CharField(max_length=160, blank=True)
    firmware_version = models.CharField(max_length=80, null=True, blank=True)
    metadata = models.JSONField(default=dict, validators=[validate_json_object])
    lifecycle_status = models.CharField(
        max_length=24,
        choices=DeviceLifecycleStatus.choices,
        default=DeviceLifecycleStatus.PENDING_REGISTRATION,
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("device_identifier",)
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    lifecycle_status__in=[choice for choice, _label in DeviceLifecycleStatus.choices]
                ),
                name="ck_device_lifecycle_status",
            ),
        ]
        indexes = [models.Index(fields=("device_type", "lifecycle_status"), name="idx_device_type_status")]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            stored_identifier = type(self).objects.filter(pk=self.pk).values_list(
                "device_identifier", flat=True
            ).first()
            if stored_identifier is not None and stored_identifier != self.device_identifier:
                raise ValidationError({"device_identifier": "A registered device identifier is immutable."})
        super().save(*args, **kwargs)

    def __str__(self):
        return self.device_identifier


class DeviceAssignment(models.Model):
    """Tenant-scoped assignment history for a persistent platform device identity."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey(Device, on_delete=models.PROTECT, related_name="assignments")
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="device_assignments")
    assigned_at = models.DateTimeField(auto_now_add=True)
    released_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(
        max_length=12,
        choices=DeviceAssignmentStatus.choices,
        default=DeviceAssignmentStatus.ACTIVE,
    )
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="device_assignments_created",
    )
    released_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="device_assignments_released",
    )

    class Meta:
        ordering = ("-assigned_at",)
        constraints = [
            models.UniqueConstraint(
                fields=("id", "tenant", "device"), name="uq_device_assignment_scope_ref"
            ),
            models.UniqueConstraint(
                fields=("device",),
                condition=models.Q(status=DeviceAssignmentStatus.ACTIVE),
                name="uq_device_active_assignment",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(status=DeviceAssignmentStatus.ACTIVE, released_at__isnull=True)
                    | models.Q(status=DeviceAssignmentStatus.RELEASED, released_at__isnull=False)
                ),
                name="ck_device_assignment_release",
            ),
        ]
        indexes = [
            models.Index(fields=("tenant", "status", "device"), name="idx_devassign_tenant_status"),
            models.Index(fields=("device", "assigned_at"), name="idx_devassign_device_time"),
        ]


class DeviceCredential(models.Model):
    """Certificate identity metadata only; private keys remain on device/secure hardware."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey(Device, on_delete=models.PROTECT, related_name="credentials")
    credential_type = models.CharField(
        max_length=32,
        choices=(("mtls_certificate", "mTLS certificate"),),
        default="mtls_certificate",
    )
    certificate_serial_number = models.CharField(max_length=160)
    certificate_fingerprint = models.CharField(
        max_length=64,
        validators=[RegexValidator(r"\A[0-9a-fA-F]{64}\Z", "Use a SHA-256 certificate fingerprint.")],
    )
    issuer_reference = models.CharField(max_length=512)
    valid_from = models.DateTimeField()
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(
        max_length=12,
        choices=DeviceCredentialStatus.choices,
        default=DeviceCredentialStatus.PENDING,
    )
    external_credential_reference = models.CharField(max_length=512, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=("id", "device"), name="uq_device_credential_scope_ref"
            ),
            models.UniqueConstraint(
                fields=("certificate_fingerprint",), name="uq_device_credential_fingerprint"
            ),
            models.UniqueConstraint(
                fields=("issuer_reference", "certificate_serial_number"),
                name="uq_device_credential_issuer_serial",
            ),
            models.CheckConstraint(
                condition=models.Q(expires_at__gt=models.F("valid_from")),
                name="ck_device_credential_validity",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(status=DeviceCredentialStatus.REVOKED, revoked_at__isnull=False)
                    | models.Q(
                        status__in=[DeviceCredentialStatus.PENDING, DeviceCredentialStatus.ACTIVE],
                        revoked_at__isnull=True,
                    )
                ),
                name="ck_device_credential_revocation",
            ),
        ]
        indexes = [
            models.Index(fields=("device", "status"), name="idx_devcred_device_status"),
            models.Index(fields=("certificate_serial_number",), name="idx_devcred_serial"),
        ]

    def clean(self):
        super().clean()
        self.certificate_fingerprint = self.certificate_fingerprint.lower()
        validate_no_private_key_material(
            {
                "certificate_serial_number": self.certificate_serial_number,
                "certificate_fingerprint": self.certificate_fingerprint,
                "issuer_reference": self.issuer_reference,
                "external_credential_reference": self.external_credential_reference,
            }
        )
        if self.expires_at <= self.valid_from:
            raise ValidationError({"expires_at": "Must be later than valid_from."})

    def is_valid_at(self, moment):
        return (
            self.status == DeviceCredentialStatus.ACTIVE
            and self.revoked_at is None
            and self.valid_from <= moment < self.expires_at
        )


class DeviceCapability(models.Model):
    """Descriptive device capability; it is not an authorization grant."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey(Device, on_delete=models.PROTECT, related_name="capabilities")
    capability_code = models.CharField(
        max_length=120,
        validators=[RegexValidator(r"\A[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*\Z")],
    )
    capability_version = models.CharField(max_length=40)
    configuration = models.JSONField(default=dict, validators=[validate_json_object])
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("capability_code",)
        constraints = [
            models.UniqueConstraint(
                fields=("device", "capability_code"), name="uq_device_capability_code"
            ),
        ]

    def clean(self):
        super().clean()
        validate_json_object(self.configuration)


class DeviceStatus(models.Model):
    """Latest operational snapshot only; event and telemetry history live elsewhere."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.OneToOneField(Device, on_delete=models.PROTECT, related_name="status")
    connection_state = models.CharField(
        max_length=16,
        choices=DeviceConnectionState.choices,
        default=DeviceConnectionState.UNKNOWN,
    )
    last_seen_at = models.DateTimeField(null=True, blank=True)
    last_heartbeat_at = models.DateTimeField(null=True, blank=True)
    firmware_version = models.CharField(max_length=80, null=True, blank=True)
    health_metadata = models.JSONField(default=dict, validators=[validate_json_object])
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=("connection_state", "last_seen_at"), name="idx_devstatus_conn_seen")]

    def clean(self):
        super().clean()
        validate_json_object(self.health_metadata)


class DeviceEnrollmentAuthorization(models.Model):
    """Single-use, platform-issued authorization; only its token digest is persisted."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="device_enrollment_authorizations")
    device = models.ForeignKey(Device, on_delete=models.PROTECT, related_name="enrollment_authorizations")
    assignment = models.ForeignKey(
        DeviceAssignment, on_delete=models.PROTECT, related_name="enrollment_authorizations"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="device_enrollment_authorizations_created",
    )
    token_hash = models.CharField(max_length=64, unique=True)
    request_key_hash = models.CharField(max_length=64)
    expires_at = models.DateTimeField(db_index=True)
    consumed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("id", "tenant", "device"), name="uq_enroll_auth_scope_ref"
            ),
            models.UniqueConstraint(
                fields=("tenant", "request_key_hash"), name="uq_enroll_auth_tenant_req_hash"
            ),
        ]
        indexes = [
            models.Index(fields=("tenant", "device", "created_at"), name="ix_enroll_auth_tenant_dev"),
        ]


class DeviceIssuanceIntent(models.Model):
    """Durable issuance/reconciliation ledger; contains public CSR and certificate metadata only."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="device_issuance_intents")
    device = models.ForeignKey(Device, on_delete=models.PROTECT, related_name="issuance_intents")
    authorization = models.OneToOneField(
        DeviceEnrollmentAuthorization, on_delete=models.PROTECT, related_name="issuance_intent"
    )
    idempotency_key_hash = models.CharField(max_length=64)
    csr_pem = models.TextField()
    csr_sha256 = models.CharField(max_length=64)
    profile_version = models.CharField(max_length=40, default="supa-device-v1")
    issuer_request_reference = models.UUIDField(default=uuid.uuid4, unique=True)
    status = models.CharField(
        max_length=24,
        choices=EnrollmentIntentStatus.choices,
        default=EnrollmentIntentStatus.READY,
        db_index=True,
    )
    attempts = models.PositiveIntegerField(default=0)
    claim_token = models.UUIDField(null=True, blank=True)
    lease_expires_at = models.DateTimeField(null=True, blank=True)
    attempt_started_at = models.DateTimeField(null=True, blank=True)
    correlation_id = models.UUIDField(null=True, blank=True, db_index=True)
    issuer_reference = models.CharField(max_length=512, blank=True)
    certificate_reference = models.CharField(max_length=512, blank=True)
    revocation_request_reference = models.UUIDField(default=uuid.uuid4, unique=True)
    revocation_submitted_at = models.DateTimeField(null=True, blank=True)
    revocation_confirmed_at = models.DateTimeField(null=True, blank=True)
    revocation_evidence_reference = models.CharField(max_length=512, blank=True)
    recovery_reason_code = models.CharField(max_length=64, blank=True)
    certificate_serial_number = models.CharField(max_length=160, blank=True)
    certificate_fingerprint = models.CharField(max_length=64, blank=True)
    issued_certificate_pem = models.TextField(blank=True, validators=[validate_public_certificate_pem])
    issued_chain_pem = models.JSONField(default=list, validators=[validate_public_certificate_chain])
    valid_from = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    external_credential_reference = models.CharField(max_length=512, blank=True)
    bound_credential = models.OneToOneField(
        DeviceCredential,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="issuance_intent",
    )
    last_error_code = models.CharField(max_length=64, blank=True)
    issued_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("tenant", "idempotency_key_hash"), name="uq_issue_intent_tenant_key_hash"
            ),
        ]
        indexes = [
            models.Index(fields=("tenant", "status", "created_at"), name="ix_issue_tenant_status"),
            models.Index(fields=("lease_expires_at", "status"), name="ix_issue_lease_status"),
        ]

    def clean(self):
        super().clean()
        validate_no_private_key_material({"csr_pem": self.csr_pem})
        if self.certificate_fingerprint and not re.fullmatch(r"[0-9a-f]{64}", self.certificate_fingerprint):
            raise ValidationError({"certificate_fingerprint": "Use a lowercase SHA-256 fingerprint."})
