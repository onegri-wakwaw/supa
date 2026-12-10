from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
import hashlib
from io import StringIO
import threading
import uuid

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.db import close_old_connections, connections
from django.utils import timezone
from rest_framework.test import APIClient

from platform_core.devices.activation import activate_issued_device_credential
from platform_core.devices.credentials import revoke_device_credential
from platform_core.devices.enrollment import (
    DefinitiveIssuerRejection,
    IssuedCertificate,
    ReconciliationOutcome,
    ReconciliationResult,
    RevocationOutcome,
    RevocationResult,
    create_enrollment_authorization,
    get_issued_certificate_chain,
    get_submitted_certificate_chain,
    process_issuance_intent,
    submit_enrollment_csr,
    validate_device_csr,
)
from platform_core.devices.mqtt_acl import render_mqtt_device_certificate_bindings
from platform_core.devices.models import (
    DeviceCredential,
    DeviceAssignmentStatus,
    DeviceCredentialStatus,
    DeviceEnrollmentAuthorization,
    DeviceIssuanceIntent,
    DeviceLifecycleStatus,
    EnrollmentIntentStatus,
)
from platform_core.devices.services import register_device, transition_device_lifecycle
from platform_core.devices.step_ca import StepCaTrustVerifier
from platform_core.models import (
    AuditEvent,
    Membership,
    MembershipStatus,
    PlatformRole,
    Tenant,
    TenantRole,
    TenantStatus,
    User,
    UserPlatformRole,
)


@pytest.fixture
def tenant(db):
    return Tenant.objects.create(name="Enrollment Tenant", slug=f"enrollment-{uuid.uuid4().hex[:10]}", status=TenantStatus.ACTIVE)


@pytest.fixture
def platform_admin(db):
    actor = User.objects.create_user(
        email=f"enrollment-admin-{uuid.uuid4().hex[:8]}@example.test",
        password="Strong-password-123",
    )
    UserPlatformRole.objects.create(user=actor, role=PlatformRole.PLATFORM_ADMIN)
    return actor


@pytest.fixture
def tenant_admin(db, tenant):
    actor = User.objects.create_user(
        email=f"enrollment-tenant-admin-{uuid.uuid4().hex[:8]}@example.test",
        password="Strong-password-123",
    )
    Membership.objects.create(
        user=actor,
        tenant=tenant,
        role=TenantRole.TENANT_ADMIN,
        status=MembershipStatus.ACTIVE,
    )
    return actor


@pytest.fixture
def registered_device(platform_admin, tenant):
    return register_device(
        actor=platform_admin,
        tenant=tenant,
        device_identifier=f"enrollment-device-{uuid.uuid4().hex[:8]}",
        device_type="environmental_sensor",
    )


def make_csr(device_id, *, common_name=None, san_uri=None):
    private_key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name or str(device_id))])
    request = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(name)
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.UniformResourceIdentifier(san_uri or f"urn:supa:device:{device_id}")]
            ),
            critical=False,
        )
        .sign(private_key, hashes.SHA256())
    )
    return private_key, request.public_bytes(serialization.Encoding.PEM)


class FakeIssuer:
    def __init__(self, csr_factory):
        self.csr_factory = csr_factory
        self.issue_calls = []
        self.reconcile_calls = []
        self.revoke_calls = []
        self.reconcile_revocation_calls = []
        self.revocation_outcome = RevocationOutcome.CONFIRMED
        self.reconciliation_revocation_outcome = RevocationOutcome.CONFIRMED
        self.on_revoke = None
        self.revoke_started = None
        self.revoke_release = None
        self.after_issue = "issued"
        self.prepared = None

    def issue(self, *, request_reference, csr_pem, profile_version):
        self.issue_calls.append((request_reference, csr_pem, profile_version))
        if self.after_issue == "reject":
            raise DefinitiveIssuerRejection()
        issued = self.csr_factory()
        certificate = x509.load_pem_x509_certificate(issued.certificate_pem)
        self.prepared = replace(
            issued,
            issuer_request_reference=request_reference,
            certificate_reference=f"test-certificate:{certificate.serial_number}",
            certificate_serial_number=str(certificate.serial_number),
            certificate_fingerprint=certificate.fingerprint(hashes.SHA256()).hex(),
        )
        if self.after_issue == "timeout_after_issue":
            raise TimeoutError("synthetic ambiguous response loss")
        if self.after_issue == "transport_error":
            raise OSError("synthetic transport failure")
        return self.prepared

    def reconcile(self, *, request_reference):
        self.reconcile_calls.append(request_reference)
        if self.after_issue == "unknown_lookup":
            return ReconciliationResult(ReconciliationOutcome.UNKNOWN)
        if self.after_issue == "not_issued":
            return ReconciliationResult(ReconciliationOutcome.DEFINITIVELY_NOT_ISSUED)
        if self.prepared is None:
            return ReconciliationResult(ReconciliationOutcome.DEFINITIVELY_NOT_ISSUED)
        return ReconciliationResult(ReconciliationOutcome.ISSUED, self.prepared)

    def revoke(self, *, issuer_reference, certificate_reference, revocation_reference):
        self.revoke_calls.append((issuer_reference, certificate_reference, revocation_reference))
        if self.revoke_started is not None:
            self.revoke_started.set()
            self.revoke_release.wait(timeout=10)
        if self.on_revoke is not None:
            self.on_revoke()
        if isinstance(self.revocation_outcome, Exception):
            raise self.revocation_outcome
        return RevocationResult(
            self.revocation_outcome,
            issuer_reference,
            certificate_reference,
            revocation_reference,
            "test-revocation-evidence" if self.revocation_outcome == RevocationOutcome.CONFIRMED else "",
        )

    def reconcile_revocation(self, *, issuer_reference, certificate_reference, revocation_reference):
        self.reconcile_revocation_calls.append((issuer_reference, certificate_reference, revocation_reference))
        if isinstance(self.reconciliation_revocation_outcome, Exception):
            raise self.reconciliation_revocation_outcome
        return RevocationResult(
            self.reconciliation_revocation_outcome,
            issuer_reference,
            certificate_reference,
            revocation_reference,
            "test-revocation-evidence" if self.reconciliation_revocation_outcome == RevocationOutcome.CONFIRMED else "",
        )


class FakeChainVerifier:
    def __init__(self, root_certificate, *, reject=False):
        self.root_certificate = root_certificate
        self.reject = reject

    def verify_chain(self, *, certificate_pem, chain_pem):
        if self.reject:
            return False
        if len(chain_pem) != 1:
            raise ValueError("unexpected test chain")
        root = x509.load_pem_x509_certificate(chain_pem[0])
        leaf = x509.load_pem_x509_certificate(certificate_pem)
        if root.fingerprint(hashes.SHA256()) != self.root_certificate.fingerprint(hashes.SHA256()):
            raise ValueError("issuer root is not trusted")
        leaf.verify_directly_issued_by(root)
        root.verify_directly_issued_by(root)
        return True


@pytest.fixture
def certificate_material():
    root_key = ec.generate_private_key(ec.SECP256R1())
    root_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "SUPA test root")])
    now = timezone.now().replace(microsecond=0)
    root = (
        x509.CertificateBuilder()
        .subject_name(root_name)
        .issuer_name(root_name)
        .public_key(root_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before((now - timedelta(days=1)).replace(tzinfo=None))
        .not_valid_after((now + timedelta(days=365)).replace(tzinfo=None))
        .add_extension(x509.BasicConstraints(ca=True, path_length=1), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=None,
                decipher_only=None,
            ),
            critical=True,
        )
        .sign(root_key, hashes.SHA256())
    )
    root_pem = root.public_bytes(serialization.Encoding.PEM)

    def build_issued(device_id, csr_pem, *, san_uri=None, max_validity=timedelta(hours=23)):
        csr = x509.load_pem_x509_csr(csr_pem)
        not_before = now - timedelta(seconds=30)
        leaf = (
            x509.CertificateBuilder()
            .subject_name(csr.subject)
            .issuer_name(root_name)
            .public_key(csr.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(not_before.replace(tzinfo=None))
            .not_valid_after((not_before + max_validity).replace(tzinfo=None))
            .add_extension(
                x509.SubjectAlternativeName(
                    [x509.UniformResourceIdentifier(san_uri or f"urn:supa:device:{device_id}")]
                ),
                critical=False,
            )
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    content_commitment=False,
                    key_encipherment=False,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=False,
                    crl_sign=False,
                    encipher_only=None,
                    decipher_only=None,
                ),
                critical=True,
            )
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
            .sign(root_key, hashes.SHA256())
        )
        return IssuedCertificate(
            certificate_pem=leaf.public_bytes(serialization.Encoding.PEM),
            chain_pem=(root_pem,),
            issuer_reference="ca://test/issuing-root",
            external_credential_reference=f"test:{leaf.serial_number}",
        )

    return root, build_issued


@pytest.fixture
def enrollment_context(platform_admin, tenant, registered_device):
    authorization, token = create_enrollment_authorization(
        actor=platform_admin,
        tenant_id=tenant.id,
        device_id=registered_device.id,
        idempotency_key=f"authorize-{uuid.uuid4()}",
    )
    _key, csr_pem = make_csr(registered_device.id)
    intent, created = submit_enrollment_csr(
        token=token,
        idempotency_key=f"submit-{uuid.uuid4()}",
        csr_pem=csr_pem,
    )
    assert created
    return authorization, token, csr_pem, intent


def test_authorization_is_platform_only_single_use_and_token_is_not_persisted(
    platform_admin, tenant_admin, tenant, registered_device
):
    with pytest.raises(PermissionDenied, match="Platform administrator"):
        create_enrollment_authorization(
            actor=tenant_admin,
            tenant_id=tenant.id,
            device_id=registered_device.id,
            idempotency_key="tenant-admin-auth",
        )

    authorization, token = create_enrollment_authorization(
        actor=platform_admin,
        tenant_id=tenant.id,
        device_id=registered_device.id,
        idempotency_key="platform-auth-one",
    )
    assert authorization.expires_at - authorization.created_at <= timedelta(minutes=15, seconds=2)
    assert authorization.token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert token not in authorization.token_hash
    with pytest.raises(ValidationError, match="already used"):
        create_enrollment_authorization(
            actor=platform_admin,
            tenant_id=tenant.id,
            device_id=registered_device.id,
            idempotency_key="platform-auth-one",
        )

    _key, csr_pem = make_csr(registered_device.id)
    first, created = submit_enrollment_csr(
        token=token, idempotency_key="intent-replay-key", csr_pem=csr_pem
    )
    replay, replay_created = submit_enrollment_csr(
        token=token, idempotency_key="intent-replay-key", csr_pem=csr_pem
    )
    assert created and not replay_created
    assert replay.id == first.id
    assert first.authorization_id == authorization.id
    assert first.status == EnrollmentIntentStatus.READY
    assert not DeviceIssuanceIntent.objects.filter(csr_pem=token).exists()
    assert token not in str(AuditEvent.objects.filter(tenant=tenant).values("metadata"))
    with pytest.raises(PermissionDenied, match="already been consumed"):
        submit_enrollment_csr(token=token, idempotency_key="different-key", csr_pem=csr_pem)


def test_csr_profile_rejects_extra_subject_attribute(platform_admin, tenant, registered_device):
    authorization, token = create_enrollment_authorization(
        actor=platform_admin,
        tenant_id=tenant.id,
        device_id=registered_device.id,
        idempotency_key="extra-subject-auth",
    )
    private_key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, str(registered_device.id)),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "unapproved subject"),
    ])
    csr_pem = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(subject)
        .add_extension(
            x509.SubjectAlternativeName([
                x509.UniformResourceIdentifier(f"urn:supa:device:{registered_device.id}")
            ]),
            critical=False,
        )
        .sign(private_key, hashes.SHA256())
        .public_bytes(serialization.Encoding.PEM)
    )
    with pytest.raises(ValidationError, match="CN"):
        submit_enrollment_csr(token=token, idempotency_key="extra-subject-submit", csr_pem=csr_pem)
    authorization.refresh_from_db()
    assert authorization.consumed_at is None


def test_authorization_rejects_expired_token_and_invalid_or_wrong_device_csr(
    platform_admin, tenant, registered_device
):
    authorization, token = create_enrollment_authorization(
        actor=platform_admin,
        tenant_id=tenant.id,
        device_id=registered_device.id,
        idempotency_key="expired-test-auth",
    )
    authorization.expires_at = timezone.now() - timedelta(seconds=1)
    authorization.save(update_fields=("expires_at",))
    _key, csr_pem = make_csr(registered_device.id)
    with pytest.raises(PermissionDenied, match="invalid or unavailable"):
        submit_enrollment_csr(token=token, idempotency_key="expired-submit", csr_pem=csr_pem)

    _key, mismatched_csr = make_csr(uuid.uuid4())
    with pytest.raises(ValidationError, match="CN"):
        validate_device_csr(mismatched_csr, expected_device_id=registered_device.id)


def test_public_enrollment_api_requires_platform_authorization_and_is_idempotent(
    platform_admin, tenant_admin, tenant, registered_device
):
    admin_client = APIClient()
    admin_client.force_login(tenant_admin)
    denied = admin_client.post(
        f"/api/v1/platform/tenants/{tenant.id}/devices/{registered_device.id}/enrollment-authorizations/",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY="unauthorized",
    )
    assert denied.status_code == 403

    admin_client.force_login(platform_admin)
    response = admin_client.post(
        f"/api/v1/platform/tenants/{tenant.id}/devices/{registered_device.id}/enrollment-authorizations/",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY="api-auth-1",
    )
    assert response.status_code == 201
    token = response.data["enrollment_token"]
    assert response["Cache-Control"] == "no-store"
    _key, csr_pem = make_csr(registered_device.id)
    enrollment_client = APIClient()
    first = enrollment_client.post(
        "/api/v1/device-enrollment/submissions/",
        {"enrollment_token": token, "csr_pem": csr_pem.decode("ascii")},
        format="json",
        HTTP_IDEMPOTENCY_KEY="api-submit-1",
    )
    replay = enrollment_client.post(
        "/api/v1/device-enrollment/submissions/",
        {"enrollment_token": token, "csr_pem": csr_pem.decode("ascii")},
        format="json",
        HTTP_IDEMPOTENCY_KEY="api-submit-1",
    )
    assert first.status_code == 202
    assert replay.status_code == 202
    assert first.data == replay.data
    assert first.data["status"] == EnrollmentIntentStatus.READY
    assert DeviceIssuanceIntent.objects.get(pk=first.data["intent_id"]).authorization_id == response.data[
        "authorization_id"
    ]
    status_path = (
        f"/api/v1/platform/tenants/{tenant.id}/device-issuance-intents/{first.data['intent_id']}/"
    )
    tenant_client = APIClient()
    tenant_client.force_login(tenant_admin)
    denied_status = tenant_client.get(status_path)
    assert denied_status.status_code == 403
    admin_status = admin_client.get(status_path)
    assert admin_status.status_code == 200
    assert admin_status.data["status"] == EnrollmentIntentStatus.READY
    assert admin_status.data["revocation_evidence_reference"] == ""
    assert "csr_pem" not in admin_status.data
    assert "enrollment_token" not in admin_status.data


def test_foreign_tenant_or_tampered_authorization_cannot_submit(
    platform_admin, tenant, registered_device
):
    _authorization, token = create_enrollment_authorization(
        actor=platform_admin,
        tenant_id=tenant.id,
        device_id=registered_device.id,
        idempotency_key="cross-tenant-auth",
    )
    other_tenant = Tenant.objects.create(
        name="Other Enrollment Tenant", slug=f"other-enrollment-{uuid.uuid4().hex[:8]}", status=TenantStatus.ACTIVE
    )
    other_id = uuid.uuid4()
    # The token is scoped by its embedded tenant UUID; altering it invalidates its digest.
    import base64

    prefix, encoded = token.split(".", 1)
    payload = bytearray(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    payload[:16] = other_tenant.id.bytes
    tampered = prefix + "." + base64.urlsafe_b64encode(payload).decode().rstrip("=")
    _key, csr_pem = make_csr(registered_device.id)
    with pytest.raises(PermissionDenied, match="invalid or unavailable"):
        submit_enrollment_csr(token=tampered, idempotency_key="foreign", csr_pem=csr_pem)

    # A properly authorized device cannot submit a CSR for a different immutable identity.
    _other_authorization, other_token = create_enrollment_authorization(
        actor=platform_admin,
        tenant_id=tenant.id,
        device_id=registered_device.id,
        idempotency_key="wrong-csr-auth",
    )
    _key, wrong_csr = make_csr(other_id)
    with pytest.raises(ValidationError, match="CN"):
        submit_enrollment_csr(token=other_token, idempotency_key="wrong-csr", csr_pem=wrong_csr)
    assert DeviceEnrollmentAuthorization.objects.filter(pk=_other_authorization.id, consumed_at__isnull=True).exists()


def test_suspended_device_is_rejected_at_authorization_and_submission_boundaries(
    platform_admin, tenant, registered_device
):
    registered_device.lifecycle_status = DeviceLifecycleStatus.SUSPENDED
    registered_device.save(update_fields=("lifecycle_status", "updated_at"))
    with pytest.raises(ValidationError, match="suspended"):
        create_enrollment_authorization(
            actor=platform_admin,
            tenant_id=tenant.id,
            device_id=registered_device.id,
            idempotency_key="suspended-device-auth",
        )


def test_authorization_created_before_suspension_cannot_be_consumed_or_replayed(
    platform_admin, tenant, registered_device
):
    _authorization, token = create_enrollment_authorization(
        actor=platform_admin,
        tenant_id=tenant.id,
        device_id=registered_device.id,
        idempotency_key="suspend-before-submit-auth",
    )
    _key, csr_pem = make_csr(registered_device.id)
    registered_device.lifecycle_status = DeviceLifecycleStatus.SUSPENDED
    registered_device.save(update_fields=("lifecycle_status", "updated_at"))
    with pytest.raises(PermissionDenied, match="no longer valid"):
        submit_enrollment_csr(token=token, idempotency_key="suspend-before-submit", csr_pem=csr_pem)
    assert not DeviceIssuanceIntent.objects.exists()


def test_exact_replay_is_denied_after_device_is_suspended(
    platform_admin, tenant, registered_device
):
    _authorization, token = create_enrollment_authorization(
        actor=platform_admin,
        tenant_id=tenant.id,
        device_id=registered_device.id,
        idempotency_key="suspend-replay-auth",
    )
    _key, csr_pem = make_csr(registered_device.id)
    intent, _created = submit_enrollment_csr(
        token=token, idempotency_key="suspend-replay-submit", csr_pem=csr_pem
    )
    registered_device.lifecycle_status = DeviceLifecycleStatus.SUSPENDED
    registered_device.save(update_fields=("lifecycle_status", "updated_at"))
    with pytest.raises(PermissionDenied, match="no longer eligible"):
        submit_enrollment_csr(token=token, idempotency_key="suspend-replay-submit", csr_pem=csr_pem)
    assert DeviceIssuanceIntent.objects.get(pk=intent.id).status == EnrollmentIntentStatus.READY


def test_exact_replay_is_denied_after_assignment_is_released(
    platform_admin, tenant, registered_device
):
    from platform_core.devices.services import release_device_assignment

    authorization, token = create_enrollment_authorization(
        actor=platform_admin,
        tenant_id=tenant.id,
        device_id=registered_device.id,
        idempotency_key="replay-after-release-auth",
    )
    _key, csr_pem = make_csr(registered_device.id)
    intent, created = submit_enrollment_csr(
        token=token,
        idempotency_key="replay-after-release-submit",
        csr_pem=csr_pem,
    )
    assert created
    release_device_assignment(actor=platform_admin, tenant=tenant, device_id=registered_device.id)
    with pytest.raises(PermissionDenied, match="already been consumed"):
        submit_enrollment_csr(
            token=token,
            idempotency_key="replay-after-release-submit",
            csr_pem=csr_pem,
        )
    assert DeviceIssuanceIntent.objects.filter(pk=intent.id).exists()
    authorization.refresh_from_db()
    assert authorization.consumed_at is not None


def test_assignment_release_before_issuance_prevents_issuer_call(
    platform_admin, tenant, registered_device, certificate_material
):
    from platform_core.devices.services import release_device_assignment

    authorization, token = create_enrollment_authorization(
        actor=platform_admin,
        tenant_id=tenant.id,
        device_id=registered_device.id,
        idempotency_key="release-before-issuance-auth",
    )
    _key, csr_pem = make_csr(registered_device.id)
    intent, _created = submit_enrollment_csr(
        token=token, idempotency_key="release-before-issuance-submit", csr_pem=csr_pem
    )
    release_device_assignment(actor=platform_admin, tenant=tenant, device_id=registered_device.id)
    root, build_issued = certificate_material
    issuer = FakeIssuer(lambda: build_issued(registered_device.id, csr_pem))

    result = process_issuance_intent(
        tenant_id=tenant.id,
        intent_id=intent.id,
        issuer=issuer,
        verifier=FakeChainVerifier(root),
    )
    assert result.status == EnrollmentIntentStatus.REJECTED
    assert result.last_error_code == "active_assignment_unavailable"
    assert not issuer.issue_calls
    authorization.refresh_from_db()
    assert authorization.consumed_at is not None
    assert not DeviceCredential.objects.filter(device=registered_device).exists()


def test_assignment_release_during_issuance_revokes_before_binding(
    platform_admin, tenant, registered_device, certificate_material
):
    from platform_core.devices.services import release_device_assignment

    _authorization, token = create_enrollment_authorization(
        actor=platform_admin,
        tenant_id=tenant.id,
        device_id=registered_device.id,
        idempotency_key="release-during-issuance-auth",
    )
    _key, csr_pem = make_csr(registered_device.id)
    intent, _created = submit_enrollment_csr(
        token=token, idempotency_key="release-during-issuance-submit", csr_pem=csr_pem
    )
    root, build_issued = certificate_material

    class ReleasingIssuer(FakeIssuer):
        def issue(self, *, request_reference, csr_pem, profile_version):
            issued = super().issue(
                request_reference=request_reference,
                csr_pem=csr_pem,
                profile_version=profile_version,
            )
            release_device_assignment(
                actor=platform_admin, tenant=tenant, device_id=registered_device.id
            )
            return issued

    issuer = ReleasingIssuer(lambda: build_issued(registered_device.id, csr_pem))
    result = process_issuance_intent(
        tenant_id=tenant.id,
        intent_id=intent.id,
        issuer=issuer,
        verifier=FakeChainVerifier(root),
    )
    assert result.status == EnrollmentIntentStatus.REVOKED
    assert result.recovery_reason_code == "active_assignment_unavailable"
    assert len(issuer.issue_calls) == 1
    assert len(issuer.revoke_calls) == 1
    assert not DeviceCredential.objects.filter(device=registered_device).exists()


def test_suspended_device_before_issuance_prevents_issuer_call(
    enrollment_context, registered_device, tenant, certificate_material
):
    _authorization, _token, _csr_pem, intent = enrollment_context
    root, _build_issued = certificate_material
    registered_device.lifecycle_status = DeviceLifecycleStatus.SUSPENDED
    registered_device.save(update_fields=("lifecycle_status", "updated_at"))
    issuer = FakeIssuer(lambda: None)
    result = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=FakeChainVerifier(root)
    )
    assert result.status == EnrollmentIntentStatus.REJECTED
    assert result.last_error_code == "device_lifecycle_ineligible"
    assert not issuer.issue_calls


def test_suspension_during_certificate_validation_revokes_before_binding(
    enrollment_context, registered_device, tenant, certificate_material
):
    _authorization, _token, csr_pem, intent = enrollment_context
    root, build_issued = certificate_material
    issuer = FakeIssuer(lambda: build_issued(registered_device.id, csr_pem))

    class SuspendingVerifier(FakeChainVerifier):
        def verify_chain(self, *, certificate_pem, chain_pem):
            result = super().verify_chain(certificate_pem=certificate_pem, chain_pem=chain_pem)
            registered_device.lifecycle_status = DeviceLifecycleStatus.SUSPENDED
            registered_device.save(update_fields=("lifecycle_status", "updated_at"))
            return result

    result = process_issuance_intent(
        tenant_id=tenant.id,
        intent_id=intent.id,
        issuer=issuer,
        verifier=SuspendingVerifier(root),
    )
    assert result.status == EnrollmentIntentStatus.REVOKED
    assert result.recovery_reason_code == "device_lifecycle_ineligible"
    assert len(issuer.revoke_calls) == 1
    assert not DeviceCredential.objects.filter(device=registered_device).exists()


def test_successful_issuance_binds_only_pending_credential_and_is_idempotent(
    enrollment_context, registered_device, tenant, certificate_material
):
    _authorization, _token, csr_pem, intent = enrollment_context
    root, build_issued = certificate_material
    issuer = FakeIssuer(lambda: build_issued(registered_device.id, csr_pem))
    verifier = FakeChainVerifier(root)

    completed = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier
    )
    assert completed.status == EnrollmentIntentStatus.BOUND
    assert completed.bound_credential_id is not None
    assert completed.attempts == 1
    credential = DeviceCredential.objects.get(pk=completed.bound_credential_id)
    assert credential.status == DeviceCredentialStatus.PENDING
    assert credential.device_id == registered_device.id
    assert credential.certificate_fingerprint == completed.certificate_fingerprint
    assert credential.certificate_serial_number == completed.certificate_serial_number
    assert completed.issued_certificate_pem
    assert completed.issued_chain_pem
    assert DeviceCredential.objects.filter(device=registered_device).count() == 1
    chain = get_issued_certificate_chain(tenant_id=tenant.id, intent_id=completed.id)
    assert chain["certificate_pem"] == completed.issued_certificate_pem
    assert chain["chain_pem"] == completed.issued_chain_pem
    assert "PRIVATE KEY" not in str(chain)
    assert issuer.issue_calls[0][0] == completed.issuer_request_reference

    replay = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier
    )
    assert replay.status == EnrollmentIntentStatus.BOUND
    assert replay.bound_credential_id == completed.bound_credential_id
    assert len(issuer.issue_calls) == 1
    registered_device.refresh_from_db()
    assert registered_device.lifecycle_status == DeviceLifecycleStatus.PENDING_REGISTRATION


def test_bound_issuance_chain_is_available_for_pending_credential_and_denied_after_revocation(
    tenant, registered_device, enrollment_context, certificate_material
):
    _authorization, _token, csr_pem, intent = enrollment_context
    root, build_issued = certificate_material
    issuer = FakeIssuer(lambda: build_issued(registered_device.id, csr_pem))
    completed = process_issuance_intent(
        tenant_id=tenant.id,
        intent_id=intent.id,
        issuer=issuer,
        verifier=FakeChainVerifier(root),
    )
    assert get_issued_certificate_chain(
        tenant_id=tenant.id, intent_id=completed.id
    )["certificate_pem"] == completed.issued_certificate_pem
    credential = DeviceCredential.objects.get(device=registered_device)
    assert credential.status == DeviceCredentialStatus.PENDING
    credential.status = DeviceCredentialStatus.ACTIVE
    credential.save(update_fields=("status",))
    assert get_issued_certificate_chain(
        tenant_id=tenant.id, intent_id=completed.id
    )["certificate_pem"] == completed.issued_certificate_pem
    credential.status = DeviceCredentialStatus.REVOKED
    credential.revoked_at = timezone.now()
    credential.save(update_fields=("status", "revoked_at"))
    with pytest.raises(PermissionDenied, match="ineligible Registry identity"):
        get_issued_certificate_chain(tenant_id=tenant.id, intent_id=completed.id)


def test_token_scoped_certificate_chain_is_bound_to_the_consumed_authorization(
    platform_admin, tenant, registered_device, enrollment_context, certificate_material
):
    authorization, token, csr_pem, intent = enrollment_context
    root, build_issued = certificate_material
    path = f"/api/v1/device-enrollment/submissions/{intent.id}/certificate-chain/"
    client = APIClient()

    assert client.post(path, {"enrollment_token": token}, format="json").status_code == 403
    assert client.post(path, {"enrollment_token": "supa1.invalid"}, format="json").status_code == 403
    assert client.post(
        path, {"enrollment_token": ""}, format="json"
    ).status_code == 400

    completed = process_issuance_intent(
        tenant_id=tenant.id,
        intent_id=intent.id,
        issuer=FakeIssuer(lambda: build_issued(registered_device.id, csr_pem)),
        verifier=FakeChainVerifier(root),
    )
    assert completed.status == EnrollmentIntentStatus.BOUND

    response = client.post(path, {"enrollment_token": token}, format="json")
    assert response.status_code == 200
    assert response.data["intent_id"] == str(completed.id)
    assert response.data["certificate_pem"] == completed.issued_certificate_pem
    assert response.data["chain_pem"] == completed.issued_chain_pem
    assert "PRIVATE KEY" not in str(response.data)
    assert response["Cache-Control"] == "no-store"

    second_authorization, second_token = create_enrollment_authorization(
        actor=platform_admin,
        tenant_id=tenant.id,
        device_id=registered_device.id,
        idempotency_key=f"second-token-{uuid.uuid4()}",
    )
    assert second_authorization.id != authorization.id
    assert client.post(path, {"enrollment_token": second_token}, format="json").status_code == 404

    replacement = "A" if token[10] != "A" else "B"
    tampered = token[:10] + replacement + token[11:]
    assert client.post(path, {"enrollment_token": tampered}, format="json").status_code == 403

    foreign_intent = uuid.uuid4()
    assert client.post(
        f"/api/v1/device-enrollment/submissions/{foreign_intent}/certificate-chain/",
        {"enrollment_token": token},
        format="json",
    ).status_code == 404


def test_token_scoped_certificate_chain_rejects_expired_authorization(
    platform_admin, tenant, registered_device, certificate_material
):
    """An authorization past its 15-minute lifetime cannot retrieve the certificate chain."""
    authorization, token = create_enrollment_authorization(
        actor=platform_admin,
        tenant_id=tenant.id,
        device_id=registered_device.id,
        idempotency_key=f"expired-auth-{uuid.uuid4()}",
    )
    _key, csr_pem = make_csr(registered_device.id)
    intent, _ = submit_enrollment_csr(
        token=token,
        idempotency_key=f"submit-expired-{uuid.uuid4()}",
        csr_pem=csr_pem,
    )

    root, build_issued = certificate_material
    completed = process_issuance_intent(
        tenant_id=tenant.id,
        intent_id=intent.id,
        issuer=FakeIssuer(lambda: build_issued(registered_device.id, csr_pem)),
        verifier=FakeChainVerifier(root),
    )
    assert completed.status == EnrollmentIntentStatus.BOUND

    # Now expire the authorization after the intent is completed
    authorization.expires_at = timezone.now() - timedelta(seconds=1)
    authorization.save(update_fields=("expires_at",))

    # The token hash is correct, but authorization is expired
    with pytest.raises(PermissionDenied, match="invalid or unavailable"):
        get_submitted_certificate_chain(intent_id=completed.id, token=token)


def test_token_scoped_certificate_chain_rejects_wrong_authorization_for_same_intent(
    platform_admin, tenant, registered_device, certificate_material
):
    """A token for a different authorization cannot retrieve the chain even for the same intent."""
    authorization, token = create_enrollment_authorization(
        actor=platform_admin,
        tenant_id=tenant.id,
        device_id=registered_device.id,
        idempotency_key=f"auth-a-{uuid.uuid4()}",
    )
    _key, csr_pem = make_csr(registered_device.id)
    intent, _ = submit_enrollment_csr(
        token=token,
        idempotency_key=f"submit-a-{uuid.uuid4()}",
        csr_pem=csr_pem,
    )

    # Create a second authorization for the same device/tenant
    second_authorization, second_token = create_enrollment_authorization(
        actor=platform_admin,
        tenant_id=tenant.id,
        device_id=registered_device.id,
        idempotency_key=f"auth-b-{uuid.uuid4()}",
    )

    root, build_issued = certificate_material
    completed = process_issuance_intent(
        tenant_id=tenant.id,
        intent_id=intent.id,
        issuer=FakeIssuer(lambda: build_issued(registered_device.id, csr_pem)),
        verifier=FakeChainVerifier(root),
    )
    assert completed.status == EnrollmentIntentStatus.BOUND

    # The second token's authorization is not bound to this intent
    with pytest.raises(DeviceIssuanceIntent.DoesNotExist, match="unavailable for this authorization"):
        get_submitted_certificate_chain(intent_id=completed.id, token=second_token)


def test_token_scoped_certificate_chain_rejects_invalid_token_hash(
    platform_admin, tenant, registered_device, certificate_material
):
    """A tampered token (wrong hash) is rejected."""
    authorization, token = create_enrollment_authorization(
        actor=platform_admin,
        tenant_id=tenant.id,
        device_id=registered_device.id,
        idempotency_key=f"tampered-auth-{uuid.uuid4()}",
    )
    _key, csr_pem = make_csr(registered_device.id)
    intent, _ = submit_enrollment_csr(
        token=token,
        idempotency_key=f"submit-tampered-{uuid.uuid4()}",
        csr_pem=csr_pem,
    )

    root, build_issued = certificate_material
    completed = process_issuance_intent(
        tenant_id=tenant.id,
        intent_id=intent.id,
        issuer=FakeIssuer(lambda: build_issued(registered_device.id, csr_pem)),
        verifier=FakeChainVerifier(root),
    )
    assert completed.status == EnrollmentIntentStatus.BOUND

    # Tamper the token
    replacement = "A" if token[10] != "A" else "B"
    tampered = token[:10] + replacement + token[11:]

    with pytest.raises(PermissionDenied, match="invalid or unavailable"):
        get_submitted_certificate_chain(intent_id=completed.id, token=tampered)


def test_certificate_chain_api_requires_platform_admin_and_bound_identity(
    platform_admin, tenant_admin, tenant, registered_device, enrollment_context, certificate_material
):
    _authorization, _token, csr_pem, intent = enrollment_context
    root, build_issued = certificate_material
    path = f"/api/v1/platform/tenants/{tenant.id}/device-issuance-intents/{intent.id}/certificate-chain/"

    unbound_admin = APIClient()
    unbound_admin.force_login(platform_admin)
    assert unbound_admin.get(path).status_code == 403

    completed = process_issuance_intent(
        tenant_id=tenant.id,
        intent_id=intent.id,
        issuer=FakeIssuer(lambda: build_issued(registered_device.id, csr_pem)),
        verifier=FakeChainVerifier(root),
    )
    assert completed.status == EnrollmentIntentStatus.BOUND

    tenant_client = APIClient()
    tenant_client.force_login(tenant_admin)
    assert tenant_client.get(path).status_code == 403

    admin_client = APIClient()
    admin_client.force_login(platform_admin)
    response = admin_client.get(path)
    assert response.status_code == 200
    assert response.data["intent_id"] == str(completed.id)
    assert response.data["device_id"] == str(registered_device.id)
    assert response.data["certificate_pem"] == completed.issued_certificate_pem
    assert response.data["chain_pem"] == completed.issued_chain_pem
    assert response.data["certificate_fingerprint"] == completed.certificate_fingerprint
    assert "PRIVATE KEY" not in str(response.data)
    assert response["Cache-Control"] == "no-store"

    other_tenant = Tenant.objects.create(
        name="Foreign chain tenant",
        slug=f"foreign-chain-{uuid.uuid4().hex[:8]}",
        status=TenantStatus.ACTIVE,
    )
    foreign_path = (
        f"/api/v1/platform/tenants/{other_tenant.id}/device-issuance-intents/"
        f"{completed.id}/certificate-chain/"
    )
    assert admin_client.get(foreign_path).status_code == 404

    credential = DeviceCredential.objects.get(pk=completed.bound_credential_id)
    credential.status = DeviceCredentialStatus.REVOKED
    credential.revoked_at = timezone.now()
    credential.save(update_fields=("status", "revoked_at"))
    assert admin_client.get(path).status_code == 403


def test_unknown_issuer_result_is_reconciled_not_blindly_resubmitted(
    enrollment_context, registered_device, tenant, certificate_material
):
    _authorization, _token, csr_pem, intent = enrollment_context
    root, build_issued = certificate_material
    issuer = FakeIssuer(lambda: build_issued(registered_device.id, csr_pem))
    issuer.after_issue = "timeout_after_issue"
    verifier = FakeChainVerifier(root)

    unknown = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier
    )
    assert unknown.status == EnrollmentIntentStatus.UNKNOWN
    assert unknown.attempts == 1
    assert len(issuer.issue_calls) == 1

    issuer.after_issue = "issued"
    reconciled = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier
    )
    assert reconciled.status == EnrollmentIntentStatus.BOUND
    assert len(issuer.issue_calls) == 1
    assert issuer.reconcile_calls == [intent.issuer_request_reference]


def test_suspension_during_ambiguous_issuance_reconciles_then_revokes(
    enrollment_context, registered_device, tenant, certificate_material
):
    _authorization, _token, csr_pem, intent = enrollment_context
    root, build_issued = certificate_material
    issuer = FakeIssuer(lambda: build_issued(registered_device.id, csr_pem))
    issuer.after_issue = "timeout_after_issue"
    verifier = FakeChainVerifier(root)
    assert process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier
    ).status == EnrollmentIntentStatus.UNKNOWN
    registered_device.lifecycle_status = DeviceLifecycleStatus.SUSPENDED
    registered_device.save(update_fields=("lifecycle_status", "updated_at"))
    issuer.after_issue = "issued"
    result = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier
    )
    assert result.status == EnrollmentIntentStatus.REVOKED
    assert len(issuer.issue_calls) == 1
    assert len(issuer.reconcile_calls) == 1
    assert len(issuer.revoke_calls) == 1
    assert not DeviceCredential.objects.filter(device=registered_device).exists()


def test_assignment_release_during_ambiguous_issuance_reconciles_then_revokes(
    enrollment_context, registered_device, tenant, certificate_material, platform_admin
):
    from platform_core.devices.services import release_device_assignment

    _authorization, _token, csr_pem, intent = enrollment_context
    root, build_issued = certificate_material
    issuer = FakeIssuer(lambda: build_issued(registered_device.id, csr_pem))
    issuer.after_issue = "timeout_after_issue"
    verifier = FakeChainVerifier(root)
    assert process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier
    ).status == EnrollmentIntentStatus.UNKNOWN
    release_device_assignment(actor=platform_admin, tenant=tenant, device_id=registered_device.id)
    issuer.after_issue = "issued"
    result = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier
    )
    assert result.status == EnrollmentIntentStatus.REVOKED
    assert len(issuer.issue_calls) == 1
    assert len(issuer.reconcile_calls) == 1
    assert len(issuer.revoke_calls) == 1
    assert not DeviceCredential.objects.filter(device=registered_device).exists()


def test_ambiguous_reconciliation_stays_quarantined_from_resubmission(
    enrollment_context, registered_device, tenant, certificate_material
):
    _authorization, _token, csr_pem, intent = enrollment_context
    root, build_issued = certificate_material
    issuer = FakeIssuer(lambda: build_issued(registered_device.id, csr_pem))
    issuer.after_issue = "timeout_after_issue"
    verifier = FakeChainVerifier(root)

    process_issuance_intent(tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier)
    issuer.after_issue = "unknown_lookup"
    ambiguous = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier
    )
    assert ambiguous.status == EnrollmentIntentStatus.UNKNOWN
    assert len(issuer.issue_calls) == 1
    assert len(issuer.reconcile_calls) == 1


def test_only_authoritative_no_issuance_allows_a_later_resubmission(
    enrollment_context, registered_device, tenant, certificate_material
):
    _authorization, _token, csr_pem, intent = enrollment_context
    root, build_issued = certificate_material
    issuer = FakeIssuer(lambda: build_issued(registered_device.id, csr_pem))
    issuer.after_issue = "timeout_after_issue"
    verifier = FakeChainVerifier(root)
    process_issuance_intent(tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier)

    issuer.prepared = None
    issuer.after_issue = "not_issued"
    reconciled = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier
    )
    assert reconciled.status == EnrollmentIntentStatus.READY
    assert len(issuer.issue_calls) == 1

    issuer.after_issue = "issued"
    completed = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier
    )
    assert completed.status == EnrollmentIntentStatus.BOUND
    assert len(issuer.issue_calls) == 2
    assert len(issuer.reconcile_calls) == 1


def test_definitive_rejection_and_invalid_certificate_never_bind_credentials(
    enrollment_context, registered_device, tenant, certificate_material
):
    _authorization, _token, csr_pem, intent = enrollment_context
    root, build_issued = certificate_material
    issuer = FakeIssuer(lambda: build_issued(registered_device.id, csr_pem))
    issuer.after_issue = "reject"
    verifier = FakeChainVerifier(root)
    rejected = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier
    )
    assert rejected.status == EnrollmentIntentStatus.REJECTED
    assert not DeviceCredential.objects.filter(device=registered_device).exists()

    second_auth, token = create_enrollment_authorization(
        actor=_authorization.created_by,
        tenant_id=tenant.id,
        device_id=registered_device.id,
        idempotency_key="invalid-certificate-auth",
    )
    _key, second_csr = make_csr(registered_device.id)
    second_intent, _ = submit_enrollment_csr(
        token=token, idempotency_key="invalid-certificate-submit", csr_pem=second_csr
    )
    invalid_issuer = FakeIssuer(
        lambda: build_issued(registered_device.id, second_csr, san_uri="urn:supa:device:other")
    )
    quarantined = process_issuance_intent(
        tenant_id=tenant.id, intent_id=second_intent.id, issuer=invalid_issuer, verifier=verifier
    )
    assert quarantined.status == EnrollmentIntentStatus.REVOKED
    second_auth.refresh_from_db()
    assert second_auth.consumed_at is not None
    assert not DeviceCredential.objects.filter(device=registered_device).exists()


def test_chain_verifier_must_explicitly_accept_before_metadata_is_bound(
    enrollment_context, registered_device, tenant, certificate_material
):
    _authorization, _token, csr_pem, intent = enrollment_context
    root, build_issued = certificate_material
    issuer = FakeIssuer(lambda: build_issued(registered_device.id, csr_pem))
    result = process_issuance_intent(
        tenant_id=tenant.id,
        intent_id=intent.id,
        issuer=issuer,
        verifier=FakeChainVerifier(root, reject=True),
    )
    assert result.status == EnrollmentIntentStatus.REVOKED
    assert result.recovery_reason_code == "issued_certificate_validation_failed"
    assert len(issuer.revoke_calls) == 1
    assert not DeviceCredential.objects.filter(device=registered_device).exists()


def test_certificate_validity_over_24_hours_is_quarantined(
    enrollment_context, registered_device, tenant, certificate_material
):
    _authorization, _token, csr_pem, intent = enrollment_context
    root, build_issued = certificate_material
    issuer = FakeIssuer(
        lambda: build_issued(registered_device.id, csr_pem, max_validity=timedelta(hours=25))
    )
    result = process_issuance_intent(
        tenant_id=tenant.id,
        intent_id=intent.id,
        issuer=issuer,
        verifier=FakeChainVerifier(root),
    )
    assert result.status == EnrollmentIntentStatus.REVOKED
    assert len(issuer.revoke_calls) == 1
    assert not DeviceCredential.objects.filter(device=registered_device).exists()


def test_revocation_timeout_reconciles_same_target_until_authoritatively_confirmed(
    enrollment_context, registered_device, tenant, certificate_material
):
    _authorization, _token, csr_pem, intent = enrollment_context
    root, build_issued = certificate_material
    issuer = FakeIssuer(
        lambda: build_issued(registered_device.id, csr_pem, san_uri="urn:supa:device:wrong")
    )
    issuer.revocation_outcome = TimeoutError("lost revoke response")
    verifier = FakeChainVerifier(root)

    unknown = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier
    )
    assert unknown.status == EnrollmentIntentStatus.REVOCATION_UNKNOWN
    assert len(issuer.revoke_calls) == 1
    revocation_reference = unknown.revocation_request_reference
    certificate_reference = unknown.certificate_reference

    unknown.lease_expires_at = timezone.now() - timedelta(seconds=1)
    unknown.save(update_fields=("lease_expires_at",))
    issuer.reconciliation_revocation_outcome = RevocationOutcome.PENDING
    pending = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier
    )
    assert pending.status == EnrollmentIntentStatus.REVOCATION_PENDING
    assert len(issuer.reconcile_revocation_calls) == 1
    assert issuer.revoke_calls[0][2] == revocation_reference
    assert issuer.reconcile_revocation_calls[0][1:] == (
        certificate_reference, revocation_reference
    )

    pending.lease_expires_at = timezone.now() - timedelta(seconds=1)
    pending.save(update_fields=("lease_expires_at",))
    issuer.reconciliation_revocation_outcome = RevocationOutcome.CONFIRMED
    revoked = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier
    )
    assert revoked.status == EnrollmentIntentStatus.REVOKED
    assert revoked.revocation_confirmed_at is not None
    assert revoked.revocation_evidence_reference == "test-revocation-evidence"
    assert len(issuer.revoke_calls) == 1
    assert len(issuer.reconcile_revocation_calls) == 2
    confirmation_event = AuditEvent.objects.get(
        tenant=tenant, resource_id=str(intent.id), action="device.enrollment.revocation_confirmed"
    )
    assert confirmation_event.metadata["authoritative_evidence_reference"] == "test-revocation-evidence"
    assert not DeviceCredential.objects.filter(device=registered_device).exists()


def test_revocation_confirmation_requires_matching_authoritative_evidence(
    enrollment_context, registered_device, tenant, certificate_material
):
    _authorization, _token, csr_pem, intent = enrollment_context
    root, build_issued = certificate_material
    issuer = FakeIssuer(
        lambda: build_issued(registered_device.id, csr_pem, san_uri="urn:supa:device:bad-evidence")
    )
    original_revoke = issuer.revoke

    def missing_evidence(**kwargs):
        result = original_revoke(**kwargs)
        return replace(result, authoritative_evidence_reference="")

    issuer.revoke = missing_evidence
    result = process_issuance_intent(
        tenant_id=tenant.id,
        intent_id=intent.id,
        issuer=issuer,
        verifier=FakeChainVerifier(root),
    )
    assert result.status == EnrollmentIntentStatus.REVOCATION_UNKNOWN
    assert result.revocation_confirmed_at is None
    assert len(issuer.revoke_calls) == 1


def test_revocation_target_mismatch_is_quarantined_without_claiming_revoked(
    enrollment_context, registered_device, tenant, certificate_material
):
    _authorization, _token, csr_pem, intent = enrollment_context
    root, build_issued = certificate_material
    issuer = FakeIssuer(
        lambda: build_issued(registered_device.id, csr_pem, san_uri="urn:supa:device:wrong-target")
    )
    original_revoke = issuer.revoke

    def mismatched_target(**kwargs):
        return replace(original_revoke(**kwargs), certificate_reference="different-certificate")

    issuer.revoke = mismatched_target
    result = process_issuance_intent(
        tenant_id=tenant.id,
        intent_id=intent.id,
        issuer=issuer,
        verifier=FakeChainVerifier(root),
    )
    assert result.status == EnrollmentIntentStatus.QUARANTINED
    assert result.last_error_code == "revocation_target_mismatch"
    assert result.revocation_confirmed_at is None


def test_authoritative_revocation_not_submitted_allows_one_initial_retry(
    enrollment_context, registered_device, tenant, certificate_material
):
    _authorization, _token, csr_pem, intent = enrollment_context
    root, build_issued = certificate_material
    issuer = FakeIssuer(
        lambda: build_issued(registered_device.id, csr_pem, san_uri="urn:supa:device:not-submitted")
    )
    issuer.revocation_outcome = TimeoutError("response lost")
    issuer.reconciliation_revocation_outcome = RevocationOutcome.DEFINITIVELY_NOT_SUBMITTED
    verifier = FakeChainVerifier(root)
    unknown = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier
    )
    unknown.lease_expires_at = timezone.now() - timedelta(seconds=1)
    unknown.save(update_fields=("lease_expires_at",))
    pending = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier
    )
    assert pending.status == EnrollmentIntentStatus.REVOCATION_PENDING
    assert pending.revocation_submitted_at is None
    pending.lease_expires_at = timezone.now() - timedelta(seconds=1)
    pending.save(update_fields=("lease_expires_at",))
    issuer.revocation_outcome = RevocationOutcome.CONFIRMED
    revoked = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier
    )
    assert revoked.status == EnrollmentIntentStatus.REVOKED
    assert len(issuer.revoke_calls) == 2
    assert issuer.revoke_calls[0] == issuer.revoke_calls[1]
    assert len(issuer.reconcile_revocation_calls) == 1


def test_revocation_rejection_quarantines_and_does_not_retry(
    enrollment_context, registered_device, tenant, certificate_material
):
    _authorization, _token, csr_pem, intent = enrollment_context
    root, build_issued = certificate_material
    issuer = FakeIssuer(
        lambda: build_issued(registered_device.id, csr_pem, san_uri="urn:supa:device:bad")
    )
    issuer.revocation_outcome = RevocationOutcome.REJECTED
    verifier = FakeChainVerifier(root)
    result = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier
    )
    assert result.status == EnrollmentIntentStatus.QUARANTINED
    assert result.last_error_code == "revocation_rejected"
    replay = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier
    )
    assert replay.status == EnrollmentIntentStatus.QUARANTINED
    assert len(issuer.revoke_calls) == 1
    assert not DeviceCredential.objects.filter(device=registered_device).exists()


@pytest.mark.django_db(transaction=True)
def test_revocation_retries_are_serialized_by_intent_lease(
    enrollment_context, registered_device, tenant, certificate_material
):
    _authorization, _token, csr_pem, intent = enrollment_context
    root, build_issued = certificate_material
    issuer = FakeIssuer(
        lambda: build_issued(registered_device.id, csr_pem, san_uri="urn:supa:device:retry-safe")
    )
    issuer.revocation_outcome = RevocationOutcome.UNKNOWN
    verifier = FakeChainVerifier(root)
    issuer.revoke_started = threading.Event()
    issuer.revoke_release = threading.Event()

    def worker():
        close_old_connections()
        try:
            return process_issuance_intent(
                tenant_id=tenant.id, intent_id=intent.id, issuer=issuer, verifier=verifier
            ).status
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(worker)
        assert issuer.revoke_started.wait(timeout=10)
        second = executor.submit(worker)
        second_status = second.result(timeout=10)
        issuer.revoke_release.set()
        first_status = first.result(timeout=20)

    assert first_status == EnrollmentIntentStatus.REVOCATION_UNKNOWN
    assert second_status == EnrollmentIntentStatus.REVOCATION_PENDING
    assert len(issuer.revoke_calls) == 1


def test_issuer_response_without_authoritative_certificate_identity_is_not_revoked(
    enrollment_context, registered_device, tenant, certificate_material
):
    _authorization, _token, csr_pem, intent = enrollment_context
    root, build_issued = certificate_material
    issuer = FakeIssuer(lambda: build_issued(registered_device.id, csr_pem))
    original_issue = issuer.issue

    def missing_certificate_reference(**kwargs):
        issued = original_issue(**kwargs)
        issuer.prepared = replace(issued, certificate_reference="")
        return issuer.prepared

    issuer.issue = missing_certificate_reference
    result = process_issuance_intent(
        tenant_id=tenant.id,
        intent_id=intent.id,
        issuer=issuer,
        verifier=FakeChainVerifier(root),
    )
    assert result.status == EnrollmentIntentStatus.QUARANTINED
    assert result.last_error_code == "authoritative_issuer_certificate_identity_unavailable"
    assert not issuer.revoke_calls
    assert not DeviceCredential.objects.filter(device=registered_device).exists()


def test_intent_audit_preserves_correlation_and_revocation_references(
    platform_admin, tenant, registered_device
):
    correlation_id = uuid.uuid4()
    _authorization, token = create_enrollment_authorization(
        actor=platform_admin,
        tenant_id=tenant.id,
        device_id=registered_device.id,
        idempotency_key="audit-correlation-auth",
        correlation_id=correlation_id,
    )
    _key, csr_pem = make_csr(registered_device.id)
    intent, _created = submit_enrollment_csr(
        token=token,
        idempotency_key="audit-correlation-submit",
        csr_pem=csr_pem,
        correlation_id=correlation_id,
    )
    event = AuditEvent.objects.get(
        tenant=tenant, resource_id=str(intent.id), action="device.enrollment.submitted"
    )
    assert event.correlation_id == correlation_id
    assert str(intent.issuer_request_reference) in str(event.metadata)
    assert str(intent.revocation_request_reference) in str(event.metadata)


def test_issuer_exception_does_not_leak_exception_text_to_state(
    enrollment_context, registered_device, tenant, certificate_material
):
    _authorization, _token, _csr_pem, intent = enrollment_context
    root, _build_issued = certificate_material
    issuer = FakeIssuer(lambda: None)
    issuer.after_issue = "transport_error"
    result = process_issuance_intent(
        tenant_id=tenant.id,
        intent_id=intent.id,
        issuer=issuer,
        verifier=FakeChainVerifier(root),
    )
    assert result.status == EnrollmentIntentStatus.UNKNOWN
    assert result.last_error_code == "issuer_transport_or_internal_error"
    assert "synthetic" not in result.last_error_code


# ---------------------------------------------------------------------------
# Credential activation (R1): activation is bound to a verified issuance intent
# ---------------------------------------------------------------------------


def _write_root(root, tmp_path):
    path = tmp_path / f"activation-root-{uuid.uuid4().hex}.pem"
    path.write_bytes(root.public_bytes(serialization.Encoding.PEM))
    return path


def _issue_and_bind(*, tenant, registered_device, enrollment_context, certificate_material, csr_pem=None):
    _authorization, _token, submitted_csr, intent = enrollment_context
    root, build_issued = certificate_material
    effective_csr = csr_pem or submitted_csr
    issuer = FakeIssuer(lambda: build_issued(registered_device.id, effective_csr))
    result = process_issuance_intent(
        tenant_id=tenant.id,
        intent_id=intent.id,
        issuer=issuer,
        verifier=FakeChainVerifier(root),
    )
    assert result.status == EnrollmentIntentStatus.BOUND
    credential = DeviceCredential.objects.get(pk=result.bound_credential_id)
    assert credential.status == DeviceCredentialStatus.PENDING
    return result, credential, root


def test_activation_requires_exact_bound_intent_and_is_idempotent(
    platform_admin, tenant, registered_device, enrollment_context, certificate_material, tmp_path
):
    result, credential, root = _issue_and_bind(
        tenant=tenant,
        registered_device=registered_device,
        enrollment_context=enrollment_context,
        certificate_material=certificate_material,
    )
    verifier = StepCaTrustVerifier(_write_root(root, tmp_path))

    activated = activate_issued_device_credential(
        credential_id=credential.id,
        tenant=tenant,
        intent_id=result.id,
        verifier=verifier,
        actor=platform_admin,
    )
    assert activated.status == DeviceCredentialStatus.ACTIVE
    audit = AuditEvent.objects.filter(
        tenant=tenant,
        action="device.credential.activated",
        resource_id=str(credential.id),
    )
    assert audit.count() == 1
    assert audit.get().metadata["intent_id"] == str(result.id)

    transition_device_lifecycle(
        actor=platform_admin,
        tenant=tenant,
        device_id=registered_device.id,
        target_status=DeviceLifecycleStatus.PROVISIONING,
    )
    transition_device_lifecycle(
        actor=platform_admin,
        tenant=tenant,
        device_id=registered_device.id,
        target_status=DeviceLifecycleStatus.ACTIVE,
    )
    bindings = render_mqtt_device_certificate_bindings(tenant=tenant)
    assert f"{credential.certificate_fingerprint} {registered_device.id}" in bindings

    # Replaying the same activation is idempotent and does not duplicate audit.
    replay = activate_issued_device_credential(
        credential_id=credential.id,
        tenant=tenant,
        intent_id=result.id,
        verifier=verifier,
        actor=platform_admin,
    )
    assert replay.status == DeviceCredentialStatus.ACTIVE
    assert (
        AuditEvent.objects.filter(
            tenant=tenant,
            action="device.credential.activated",
            resource_id=str(credential.id),
        ).count()
        == 1
    )


@pytest.mark.django_db(transaction=True)
def test_activation_and_assignment_release_follow_device_first_lock_order(
    platform_admin, tenant, registered_device, enrollment_context, certificate_material, monkeypatch
):
    """A release racing activation must wait on the device row, never form a lock cycle."""
    if connections["default"].vendor != "postgresql":
        pytest.skip("row-lock ordering is verified against PostgreSQL")

    import platform_core.devices.activation as activation_module
    import platform_core.devices.services as services_module
    from platform_core.devices.services import release_device_assignment

    result, credential, root = _issue_and_bind(
        tenant=tenant,
        registered_device=registered_device,
        enrollment_context=enrollment_context,
        certificate_material=certificate_material,
    )
    assignment_lookup_entered = threading.Event()
    allow_assignment_lookup = threading.Event()
    release_reached_credential_revocation = threading.Event()
    original_assignment_lookup = activation_module._get_active_assignment
    original_force_reprovisioning = services_module._force_device_reprovisioning

    def pause_activation_before_assignment_lock(*, device_id, tenant):
        assignment_lookup_entered.set()
        if not allow_assignment_lookup.wait(timeout=10):
            raise TimeoutError("activation lock-order test timed out")
        return original_assignment_lookup(device_id=device_id, tenant=tenant)

    def observe_release_after_assignment_lock(**kwargs):
        release_reached_credential_revocation.set()
        return original_force_reprovisioning(**kwargs)

    monkeypatch.setattr(activation_module, "_get_active_assignment", pause_activation_before_assignment_lock)
    monkeypatch.setattr(services_module, "_force_device_reprovisioning", observe_release_after_assignment_lock)

    def activate_worker():
        close_old_connections()
        try:
            with connections["default"].cursor() as cursor:
                cursor.execute("SET lock_timeout = '5s'")
            return activate_issued_device_credential(
                credential_id=credential.id,
                tenant=tenant,
                intent_id=result.id,
                verifier=FakeChainVerifier(root),
                actor=platform_admin,
            )
        finally:
            connections.close_all()

    def release_worker():
        close_old_connections()
        try:
            with connections["default"].cursor() as cursor:
                cursor.execute("SET lock_timeout = '5s'")
            return release_device_assignment(
                actor=platform_admin,
                tenant=tenant,
                device_id=registered_device.id,
            )
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        activation_future = executor.submit(activate_worker)
        assert assignment_lookup_entered.wait(timeout=10)
        release_future = executor.submit(release_worker)
        try:
            # With device-first locking, release cannot reach credential revocation
            # while activation holds the device row. The former credential-first
            # implementation reached this point and could deadlock with activation.
            release_entered_early = release_reached_credential_revocation.wait(timeout=0.5)
        finally:
            allow_assignment_lookup.set()
        activated = activation_future.result(timeout=15)
        released = release_future.result(timeout=15)

    assert not release_entered_early
    assert activated.status == DeviceCredentialStatus.ACTIVE
    assert released.status == DeviceAssignmentStatus.RELEASED
    credential.refresh_from_db()
    assert credential.status == DeviceCredentialStatus.REVOKED


def test_activation_rejects_wrong_intent_and_tampered_certificate(
    platform_admin, tenant, registered_device, enrollment_context, certificate_material, tmp_path
):
    from platform_core.devices.enrollment import create_enrollment_authorization, submit_enrollment_csr

    result, credential, root = _issue_and_bind(
        tenant=tenant,
        registered_device=registered_device,
        enrollment_context=enrollment_context,
        certificate_material=certificate_material,
    )
    verifier = StepCaTrustVerifier(_write_root(root, tmp_path))

    # A second, independent intent for the same device cannot activate the first
    # credential even though both are validly bound.
    _second_authorization, second_token = create_enrollment_authorization(
        actor=platform_admin,
        tenant_id=tenant.id,
        device_id=registered_device.id,
        idempotency_key=f"activation-second-{uuid.uuid4()}",
    )
    _key, second_csr = make_csr(registered_device.id)
    second_intent, _created = submit_enrollment_csr(
        token=second_token,
        idempotency_key=f"activation-second-submit-{uuid.uuid4()}",
        csr_pem=second_csr,
    )
    _root2, build_issued = certificate_material
    second_result = process_issuance_intent(
        tenant_id=tenant.id,
        intent_id=second_intent.id,
        issuer=FakeIssuer(lambda: build_issued(registered_device.id, second_csr)),
        verifier=FakeChainVerifier(root),
    )
    assert second_result.status == EnrollmentIntentStatus.BOUND
    with pytest.raises(ValidationError, match="not the artifact bound"):
        activate_issued_device_credential(
            credential_id=credential.id,
            tenant=tenant,
            intent_id=second_intent.id,
            verifier=verifier,
        )

    # Tampering with the stored leaf must fail key/fingerprint re-validation.
    _root2, build_issued = certificate_material
    _other_key, other_csr = make_csr(registered_device.id)
    tampered = build_issued(registered_device.id, other_csr)
    intent = DeviceIssuanceIntent.objects.get(pk=result.id)
    intent.issued_certificate_pem = tampered.certificate_pem.decode("ascii")
    intent.save(update_fields=("issued_certificate_pem",))
    with pytest.raises(ValidationError):
        activate_issued_device_credential(
            credential_id=credential.id,
            tenant=tenant,
            intent_id=result.id,
            verifier=verifier,
        )
    credential.refresh_from_db()
    assert credential.status == DeviceCredentialStatus.PENDING


def test_activation_rejects_revoked_expired_quarantined_and_foreign_tenant(
    platform_admin, tenant, registered_device, enrollment_context, certificate_material, tmp_path
):
    result, credential, root = _issue_and_bind(
        tenant=tenant,
        registered_device=registered_device,
        enrollment_context=enrollment_context,
        certificate_material=certificate_material,
    )
    verifier = StepCaTrustVerifier(_write_root(root, tmp_path))

    # Foreign tenant cannot resolve the credential at all.
    foreign = Tenant.objects.create(
        name="Activation Foreign Tenant",
        slug=f"activation-foreign-{uuid.uuid4().hex[:8]}",
        status=TenantStatus.ACTIVE,
    )
    with pytest.raises(DeviceCredential.DoesNotExist):
        activate_issued_device_credential(
            credential_id=credential.id,
            tenant=foreign,
            intent_id=result.id,
            verifier=verifier,
        )

    # Expired Registry metadata is rejected before any certificate mutation.
    now = timezone.now()
    original_valid_from = credential.valid_from
    original_expires_at = credential.expires_at
    credential.valid_from = now - timedelta(days=2)
    credential.expires_at = now - timedelta(days=1)
    credential.save(update_fields=("valid_from", "expires_at"))
    with pytest.raises(ValidationError, match="currently valid"):
        activate_issued_device_credential(
            credential_id=credential.id,
            tenant=tenant,
            intent_id=result.id,
            verifier=verifier,
        )

    credential.refresh_from_db()
    credential.valid_from = original_valid_from
    credential.expires_at = original_expires_at
    credential.save(update_fields=("valid_from", "expires_at"))

    intent = DeviceIssuanceIntent.objects.get(pk=result.id)
    intent.status = EnrollmentIntentStatus.QUARANTINED
    intent.save(update_fields=("status",))
    with pytest.raises(ValidationError, match="fully bound"):
        activate_issued_device_credential(
            credential_id=credential.id,
            tenant=tenant,
            intent_id=result.id,
            verifier=verifier,
        )
    intent.status = EnrollmentIntentStatus.BOUND
    intent.save(update_fields=("status",))

    revoked = revoke_device_credential(
        actor=platform_admin,
        tenant=tenant,
        device_id=registered_device.id,
        credential_id=credential.id,
    )
    assert revoked.status == DeviceCredentialStatus.REVOKED
    with pytest.raises(ValidationError, match="revoked"):
        activate_issued_device_credential(
            credential_id=credential.id,
            tenant=tenant,
            intent_id=result.id,
            verifier=verifier,
        )


def test_activation_api_requires_trust_root_permission_and_tenant_scope(
    platform_admin, tenant_admin, tenant, registered_device, enrollment_context,
    certificate_material, tmp_path, monkeypatch
):
    result, credential, root = _issue_and_bind(
        tenant=tenant,
        registered_device=registered_device,
        enrollment_context=enrollment_context,
        certificate_material=certificate_material,
    )
    root_path = _write_root(root, tmp_path)
    client = APIClient()
    client.force_login(tenant_admin)
    url = (
        f"/api/v1/devices/{registered_device.id}/credentials/{credential.id}/activate/"
    )
    headers = {"HTTP_X_TENANT_SLUG": tenant.slug, "HTTP_IDEMPOTENCY_KEY": "activation-api-1"}
    payload = {"intent_id": str(result.id)}

    monkeypatch.delenv("SUPA_STEP_CA_ROOT_CERTIFICATE", raising=False)
    unavailable = client.post(url, payload, format="json", **headers)
    assert unavailable.status_code == 503

    monkeypatch.setenv("SUPA_STEP_CA_ROOT_CERTIFICATE", str(root_path))
    first = client.post(url, payload, format="json", **headers)
    assert first.status_code == 200
    assert first.data["status"] == DeviceCredentialStatus.ACTIVE
    replay = client.post(url, payload, format="json", **headers)
    assert replay.status_code == 200
    assert replay.data["id"] == first.data["id"]

    other_tenant = Tenant.objects.create(
        name="Activation API Other Tenant",
        slug=f"activation-api-other-{uuid.uuid4().hex[:8]}",
        status=TenantStatus.ACTIVE,
    )
    cross = APIClient()
    cross.force_login(platform_admin)
    cross_response = cross.post(
        url,
        payload,
        format="json",
        HTTP_X_TENANT_SLUG=other_tenant.slug,
        HTTP_IDEMPOTENCY_KEY="activation-api-cross-1",
    )
    assert cross_response.status_code in {403, 404}


def test_activation_command_derives_the_bound_credential(
    tenant, registered_device, enrollment_context, certificate_material, tmp_path, monkeypatch
):
    result, credential, root = _issue_and_bind(
        tenant=tenant,
        registered_device=registered_device,
        enrollment_context=enrollment_context,
        certificate_material=certificate_material,
    )
    monkeypatch.setenv("SUPA_STEP_CA_ROOT_CERTIFICATE", str(_write_root(root, tmp_path)))
    output = StringIO()
    call_command(
        "activate_device_credential",
        "--tenant-id",
        str(tenant.id),
        "--intent-id",
        str(result.id),
        "--device-id",
        str(registered_device.id),
        stdout=output,
    )
    credential.refresh_from_db()
    assert credential.status == DeviceCredentialStatus.ACTIVE
    assert f"credential_id={credential.id}" in output.getvalue()


def test_activation_command_rejects_unbound_intent(
    platform_admin, tenant, registered_device, enrollment_context, certificate_material, tmp_path, monkeypatch
):
    from django.core.management.base import CommandError

    from platform_core.devices.enrollment import create_enrollment_authorization, submit_enrollment_csr

    _result, _credential, root = _issue_and_bind(
        tenant=tenant,
        registered_device=registered_device,
        enrollment_context=enrollment_context,
        certificate_material=certificate_material,
    )
    _authorization, token = create_enrollment_authorization(
        actor=platform_admin,
        tenant_id=tenant.id,
        device_id=registered_device.id,
        idempotency_key=f"activation-command-unbound-{uuid.uuid4()}",
    )
    _key, csr_pem = make_csr(registered_device.id)
    unbound_intent, _created = submit_enrollment_csr(
        token=token,
        idempotency_key=f"activation-command-unbound-submit-{uuid.uuid4()}",
        csr_pem=csr_pem,
    )
    monkeypatch.setenv("SUPA_STEP_CA_ROOT_CERTIFICATE", str(_write_root(root, tmp_path)))
    with pytest.raises(CommandError, match="no bound credential"):
        call_command(
            "activate_device_credential",
            "--tenant-id",
            str(tenant.id),
            "--intent-id",
            str(unbound_intent.id),
            stdout=StringIO(),
        )
