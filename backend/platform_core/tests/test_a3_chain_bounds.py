"""Certificate-chain bound regression tests for the A3 device profile.

These prove the backend never persists/returns a chain wider than the ESP32
firmware accepts (root + up to two intermediates = three CA certificates), that a
chain one wider is rejected fail-closed (revoked, no credential), and that the
real trust verifier validates a genuine root->intermediate->leaf signature chain
and rejects an invalid one.

Disposable test database and ephemeral in-memory keys only. No hardware.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from platform_core.devices.enrollment import (
    MAX_DEVICE_CHAIN_CERTIFICATES,
    IssuedCertificate,
    ReconciliationOutcome,
    ReconciliationResult,
    RevocationOutcome,
    RevocationResult,
    process_issuance_intent,
)
from platform_core.devices.models import (
    DeviceCredential,
    EnrollmentIntentStatus,
)
from platform_core.devices.services import register_device
from platform_core.devices.step_ca import StepCaTrustVerifier
from platform_core.models import (
    PlatformRole,
    Tenant,
    TenantStatus,
    User,
    UserPlatformRole,
)


def _ca_extensions(is_ca: bool, path_length: int | None):
    return (
        x509.BasicConstraints(ca=is_ca, path_length=path_length),
        x509.KeyUsage(
            digital_signature=True,
            content_commitment=False,
            key_encipherment=False,
            data_encipherment=False,
            key_agreement=False,
            key_cert_sign=is_ca,
            crl_sign=is_ca,
            encipher_only=None,
            decipher_only=None,
        ),
    )


def build_chain(ca_count: int, device_id, *, valid_signature: bool = True,
                path_lengths: list[int | None] | None = None):
    """Return (leaf_pem, ordered_ca_pems[root-last], device_key, root_pem).

    ``ca_count`` is the number of CA certificates (root + intermediates). The leaf
    is signed by the deepest intermediate (or the root when ``ca_count`` is 1).

    ``path_lengths`` optionally overrides BasicConstraints.path_length per
    certificate in construction order (index 0 = root, then intermediates). When
    omitted, each CA gets the tight valid bound (root = ca_count - 1, each
    intermediate = number of subordinates below it).
    """
    assert ca_count >= 1
    if path_lengths is not None:
        assert len(path_lengths) == ca_count
    now = datetime.now(UTC)
    ca_keys = [ec.generate_private_key(ec.SECP256R1()) for _ in range(ca_count)]
    ca_certs: list[x509.Certificate] = []
    for index, key in enumerate(ca_keys):
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"A3 test CA {index}")])
        builder = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=30))
        )
        path_length = (
            path_lengths[index] if path_lengths is not None else ca_count - 1 - index
        )
        constraints, usage = _ca_extensions(True, path_length)
        builder = builder.add_extension(constraints, critical=True).add_extension(usage, critical=True)
        if index == 0:
            cert = builder.issuer_name(subject).sign(key, hashes.SHA256())
        else:
            cert = builder.issuer_name(ca_certs[-1].subject).sign(ca_keys[index - 1], hashes.SHA256())
        ca_certs.append(cert)

    device_key = ec.generate_private_key(ec.SECP256R1())
    leaf_san = x509.SubjectAlternativeName([x509.UniformResourceIdentifier(f"urn:supa:device:{device_id}")])
    leaf = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, str(device_id))]))
        .issuer_name(ca_certs[-1].subject)
        .public_key(device_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(hours=23))
        .add_extension(leaf_san, critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(_ca_extensions(False, None)[1], critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
        .sign(ca_keys[-1] if valid_signature else ec.generate_private_key(ec.SECP256R1()), hashes.SHA256())
    )
    ordered = [cert.public_bytes(serialization.Encoding.PEM) for cert in reversed(ca_certs[1:])]
    ordered.append(ca_certs[0].public_bytes(serialization.Encoding.PEM))
    return (
        leaf.public_bytes(serialization.Encoding.PEM),
        ordered,
        device_key,
        ca_certs[0].public_bytes(serialization.Encoding.PEM),
    )


def make_csr(device_id, key) -> bytes:
    request = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, str(device_id))]))
        .add_extension(
            x509.SubjectAlternativeName([x509.UniformResourceIdentifier(f"urn:supa:device:{device_id}")]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    return request.public_bytes(serialization.Encoding.PEM)


@pytest.fixture
def tenant(db):
    return Tenant.objects.create(
        name="Chain Bound Tenant",
        slug=f"chain-{uuid.uuid4().hex[:10]}",
        status=TenantStatus.ACTIVE,
    )


@pytest.fixture
def platform_admin(db):
    actor = User.objects.create_user(
        email=f"chain-admin-{uuid.uuid4().hex[:8]}@example.test",
        password="Strong-password-123",
    )
    UserPlatformRole.objects.create(user=actor, role=PlatformRole.PLATFORM_ADMIN)
    return actor


@pytest.fixture
def registered_device(platform_admin, tenant):
    return register_device(
        actor=platform_admin,
        tenant=tenant,
        device_identifier=f"chain-device-{uuid.uuid4().hex[:8]}",
        device_type="environmental_sensor",
    )


class AcceptVerifier:
    def verify_chain(self, *, certificate_pem, chain_pem):
        return True


class ChainIssuer:
    def __init__(self, leaf_pem, ca_pems):
        self.leaf_pem = leaf_pem
        self.ca_pems = tuple(ca_pems)
        self.issue_calls = 0
        self.revoke_calls = []

    def issue(self, *, request_reference, csr_pem, profile_version):
        self.issue_calls += 1
        certificate = x509.load_pem_x509_certificate(self.leaf_pem)
        serial = str(certificate.serial_number)
        fingerprint = certificate.fingerprint(hashes.SHA256()).hex()
        return IssuedCertificate(
            certificate_pem=self.leaf_pem,
            chain_pem=self.ca_pems,
            issuer_reference="test-ca://a3-chain",
            external_credential_reference=f"ext:{serial}",
            issuer_request_reference=request_reference,
            certificate_reference=serial,
            certificate_serial_number=serial,
            certificate_fingerprint=fingerprint,
        )

    def reconcile(self, *, request_reference):
        return ReconciliationResult(ReconciliationOutcome.DEFINITIVELY_NOT_ISSUED)

    def revoke(self, *, issuer_reference, certificate_reference, revocation_reference):
        self.revoke_calls.append((issuer_reference, certificate_reference, revocation_reference))
        return RevocationResult(
            RevocationOutcome.CONFIRMED,
            issuer_reference,
            certificate_reference,
            revocation_reference,
            "test-a3-chain-evidence",
        )

    def reconcile_revocation(self, *, issuer_reference, certificate_reference, revocation_reference):
        return RevocationResult(
            RevocationOutcome.CONFIRMED,
            issuer_reference,
            certificate_reference,
            revocation_reference,
            "test-a3-chain-evidence",
        )


def _submit_for_intent(platform_admin, tenant, device, csr_pem):
    from platform_core.devices.enrollment import (
        create_enrollment_authorization,
        submit_enrollment_csr,
    )

    _authorization, token = create_enrollment_authorization(
        actor=platform_admin,
        tenant_id=tenant.id,
        device_id=device.id,
        idempotency_key=f"chain-auth-{uuid.uuid4()}",
    )
    intent, _created = submit_enrollment_csr(
        token=token,
        idempotency_key=f"chain-submit-{uuid.uuid4()}",
        csr_pem=csr_pem,
    )
    return intent


def test_trust_verifier_accepts_three_ca_chain(tmp_path, registered_device):
    """Root + two intermediates (the A3 maximum) must verify cryptographically."""
    leaf_pem, ca_pems, _key, root_pem = build_chain(3, registered_device.id)
    root_path = tmp_path / "root.pem"
    root_path.write_bytes(root_pem)
    assert len(ca_pems) == MAX_DEVICE_CHAIN_CERTIFICATES
    assert StepCaTrustVerifier(root_path).verify_chain(
        certificate_pem=leaf_pem, chain_pem=tuple(ca_pems)
    ) is True


def test_trust_verifier_rejects_one_over_three_ca_chain(tmp_path, registered_device):
    """A fourth CA certificate exceeds the device profile and must be rejected."""
    leaf_pem, ca_pems, _key, root_pem = build_chain(4, registered_device.id)
    root_path = tmp_path / "root.pem"
    root_path.write_bytes(root_pem)
    assert len(ca_pems) == MAX_DEVICE_CHAIN_CERTIFICATES + 1
    assert StepCaTrustVerifier(root_path).verify_chain(
        certificate_pem=leaf_pem, chain_pem=tuple(ca_pems)
    ) is False


def test_trust_verifier_rejects_invalid_signature_chain(tmp_path, registered_device):
    """A leaf not signed by its claimed issuer must fail cryptographic validation."""
    leaf_pem, ca_pems, _key, root_pem = build_chain(3, registered_device.id, valid_signature=False)
    root_path = tmp_path / "root.pem"
    root_path.write_bytes(root_pem)
    assert StepCaTrustVerifier(root_path).verify_chain(
        certificate_pem=leaf_pem, chain_pem=tuple(ca_pems)
    ) is False


def test_trust_verifier_rejects_root_path_length_violation(tmp_path, registered_device):
    """Root path_length=0 with intermediates below must be rejected."""
    # Construction order: root, int1, int2. Root allows 0 subordinate CAs but
    # two intermediates sit below it in the path.
    leaf_pem, ca_pems, _key, root_pem = build_chain(
        3, registered_device.id, path_lengths=[0, 2, 0]
    )
    root_path = tmp_path / "root.pem"
    root_path.write_bytes(root_pem)
    assert StepCaTrustVerifier(root_path).verify_chain(
        certificate_pem=leaf_pem, chain_pem=tuple(ca_pems)
    ) is False


def test_trust_verifier_rejects_intermediate_path_length_violation(tmp_path, registered_device):
    """An intermediate path_length that forbids a subordinate CA must be rejected."""
    # int1 (construction index 1) allows 0 subordinates but int2 sits below it.
    leaf_pem, ca_pems, _key, root_pem = build_chain(
        3, registered_device.id, path_lengths=[3, 0, 0]
    )
    root_path = tmp_path / "root.pem"
    root_path.write_bytes(root_pem)
    assert StepCaTrustVerifier(root_path).verify_chain(
        certificate_pem=leaf_pem, chain_pem=tuple(ca_pems)
    ) is False


def test_issuance_binds_three_ca_chain_at_the_a3_bound(
    tenant, platform_admin, registered_device, tmp_path
):
    leaf_pem, ca_pems, device_key, root_pem = build_chain(3, registered_device.id)
    root_path = tmp_path / "root.pem"
    root_path.write_bytes(root_pem)
    csr_pem = make_csr(registered_device.id, device_key)
    intent = _submit_for_intent(platform_admin, tenant, registered_device, csr_pem)

    result = process_issuance_intent(
        tenant_id=tenant.id,
        intent_id=intent.id,
        issuer=ChainIssuer(leaf_pem, ca_pems),
        verifier=StepCaTrustVerifier(root_path),
    )
    assert result.status == EnrollmentIntentStatus.BOUND
    assert len(result.issued_chain_pem) == MAX_DEVICE_CHAIN_CERTIFICATES
    credential = DeviceCredential.objects.get(device=registered_device)
    assert credential.status == "pending"


def test_issuance_rejects_and_revokes_chain_one_over_the_a3_bound(
    tenant, platform_admin, registered_device, tmp_path
):
    """A wider chain is never bound; the issued certificate is scheduled for revocation."""
    leaf_pem, ca_pems, device_key, _root_pem = build_chain(4, registered_device.id)
    csr_pem = make_csr(registered_device.id, device_key)
    intent = _submit_for_intent(platform_admin, tenant, registered_device, csr_pem)

    issuer = ChainIssuer(leaf_pem, ca_pems)
    result = process_issuance_intent(
        tenant_id=tenant.id,
        intent_id=intent.id,
        issuer=issuer,
        # Even a permissive verifier cannot bypass the length bound.
        verifier=AcceptVerifier(),
    )
    assert result.status in {
        EnrollmentIntentStatus.REVOKED,
        EnrollmentIntentStatus.REVOCATION_PENDING,
        EnrollmentIntentStatus.REVOCATION_UNKNOWN,
    }
    assert not DeviceCredential.objects.filter(device=registered_device).exists()
    assert issuer.issue_calls == 1
    # The issued certificate is revoked (fail-closed), never bound to the device.
    assert len(issuer.revoke_calls) == 1