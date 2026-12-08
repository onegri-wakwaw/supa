"""Positive-path device enrollment integration tests (disposable, no hardware).

These tests prove the complete enrollment flow through the *real* backend service
and HTTP API code paths, using:

* the Django test database (disposable), and
* the real :class:`StepCaIssuer` adapter wired to an **in-process synthetic
  step-ca stand-in** that signs CSRs with an ephemeral, in-memory root key.

The synthetic root key and device private keys are generated per test and never
leave the process; no user CA, ESP32 key, or production credential is touched.
The stand-in implements the same HTTP ``/sign`` / ``/revoke`` JSON contract as
the isolated step-ca POC, so the real adapter's request building, response
parsing, journaling, and chain assembly are all exercised.
"""
from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from django.core.exceptions import PermissionDenied
from rest_framework.test import APIClient

from platform_core.devices.enrollment import process_issuance_intent
from platform_core.devices.models import (
    DeviceCredential,
    DeviceCredentialStatus,
    DeviceIssuanceIntent,
    EnrollmentIntentStatus,
)
from platform_core.devices.services import register_device
from platform_core.devices.step_ca import (
    StepCaConfig,
    StepCaIssuer,
    StepCaJournal,
    StepCaTrustVerifier,
)
from platform_core.models import (
    Membership,
    MembershipStatus,
    PlatformRole,
    Tenant,
    TenantRole,
    TenantStatus,
    User,
    UserPlatformRole,
)


# ---------------------------------------------------------------------------
# In-process synthetic step-ca stand-in
# ---------------------------------------------------------------------------


class _FakeResponse:
    def __init__(self, payload: bytes, status: int):
        self._payload = payload
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, _limit=-1):
        return self._payload


class _FakeProcessResult:
    returncode = 0
    stdout = "t" * 128


class InProcessStepCa:
    """Signs device CSRs with an ephemeral in-memory root implementing the step-ca JSON contract."""

    def __init__(self, *, lifetime: timedelta = timedelta(hours=23),
                 backdate: timedelta = timedelta(minutes=1)):
        self.root_key = ec.generate_private_key(ec.SECP256R1())
        self.root_name = x509.Name(
            [x509.NameAttribute(NameOID.COMMON_NAME, "SUPA in-process synthetic root")]
        )
        now = datetime.now(UTC)
        self.root = (
            x509.CertificateBuilder()
            .subject_name(self.root_name)
            .issuer_name(self.root_name)
            .public_key(self.root_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=30))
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
            .sign(self.root_key, hashes.SHA256())
        )
        self.root_pem = self.root.public_bytes(serialization.Encoding.PEM)
        self.sign_calls: list[str] = []
        self.revoke_calls: list[str] = []
        self.sign_status_override: int | None = None
        self.force_timeout = False
        self._lifetime = lifetime
        self._backdate = backdate

    def write_root(self, path) -> None:
        path.write_bytes(self.root_pem)

    def issue_leaf(self, csr_pem: bytes) -> x509.Certificate:
        csr = x509.load_pem_x509_csr(csr_pem)
        san = csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        now = datetime.now(UTC)
        return (
            x509.CertificateBuilder()
            .subject_name(csr.subject)
            .issuer_name(self.root.subject)
            .public_key(csr.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - self._backdate)
            .not_valid_after(now - self._backdate + self._lifetime)
            .add_extension(san, critical=False)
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
            .sign(self.root_key, hashes.SHA256())
        )

    def urlopen(self, request, **_kwargs):
        url = request.full_url
        if url.endswith("/sign"):
            self.sign_calls.append(url)
            if self.force_timeout:
                raise TimeoutError("synthetic ambiguous signing outcome")
            payload = json.loads(request.data)
            leaf = self.issue_leaf(payload["csr"].encode("ascii"))
            leaf_pem = leaf.public_bytes(serialization.Encoding.PEM).decode("ascii")
            root_pem = self.root_pem.decode("ascii")
            body = json.dumps(
                {"crt": leaf_pem, "ca": root_pem, "certChain": [leaf_pem, root_pem]}
            ).encode("utf-8")
            return _FakeResponse(body, self.sign_status_override or 201)
        if url.endswith("/revoke"):
            self.revoke_calls.append(url)
            return _FakeResponse(json.dumps({"status": "ok"}).encode("utf-8"), 200)
        raise AssertionError(f"unexpected CA URL: {url}")

    def command_runner(self, _args, **_kwargs):
        return _FakeProcessResult()

    def build_issuer(self, tmp_path, *, journal_path=None) -> StepCaIssuer:
        root_path = tmp_path / "in-process-root.pem"
        self.write_root(root_path)
        password_path = tmp_path / "in-process-provisioner-password"
        password_path.write_text("test-only\n", encoding="utf-8")
        config = StepCaConfig(
            ca_url="https://localhost:19443/1.0",
            root_certificate_path=root_path,
            provisioner_name="admin",
            provisioner_password_file=password_path,
            journal_path=journal_path or (tmp_path / "in-process-journal.sqlite3"),
        )
        return StepCaIssuer(
            config,
            journal=StepCaJournal(config.journal_path),
            urlopen=self.urlopen,
            command_runner=self.command_runner,
        )

    def trust_verifier(self, tmp_path) -> StepCaTrustVerifier:
        root_path = tmp_path / "in-process-root.pem"
        self.write_root(root_path)
        return StepCaTrustVerifier(root_path)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def tenant(db):
    return Tenant.objects.create(
        name="Positive Path Tenant",
        slug=f"positive-{uuid.uuid4().hex[:10]}",
        status=TenantStatus.ACTIVE,
    )


@pytest.fixture
def platform_admin(db):
    actor = User.objects.create_user(
        email=f"positive-admin-{uuid.uuid4().hex[:8]}@example.test",
        password="Strong-password-123",
    )
    UserPlatformRole.objects.create(user=actor, role=PlatformRole.PLATFORM_ADMIN)
    return actor


@pytest.fixture
def tenant_admin(db, tenant):
    actor = User.objects.create_user(
        email=f"positive-tenant-admin-{uuid.uuid4().hex[:8]}@example.test",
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
        device_identifier=f"positive-device-{uuid.uuid4().hex[:8]}",
        device_type="environmental_sensor",
    )


@pytest.fixture
def step_ca():
    return InProcessStepCa()


def make_csr(device_id, *, common_name=None, san_uri=None, key=None):
    key = key or ec.generate_private_key(ec.SECP256R1())
    request = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(
            x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name or str(device_id))])
        )
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.UniformResourceIdentifier(san_uri or f"urn:supa:device:{device_id}")]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    return key, request.public_bytes(serialization.Encoding.PEM)


def _authorize(client, tenant, device, key):
    return client.post(
        f"/api/v1/platform/tenants/{tenant.id}/devices/{device.id}/enrollment-authorizations/",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key,
    )


def _submit(client, token, csr_pem, key):
    return client.post(
        "/api/v1/device-enrollment/submissions/",
        {"enrollment_token": token, "csr_pem": csr_pem.decode("ascii")},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key,
    )


# ---------------------------------------------------------------------------
# Positive-path tests
# ---------------------------------------------------------------------------


def test_positive_path_enrollment_end_to_end(
    platform_admin, tenant, registered_device, step_ca, tmp_path
):
    """Authorize -> submit -> issue (real adapter/synthetic CA) -> retrieve -> validate."""
    admin = APIClient()
    admin.force_login(platform_admin)

    authorization = _authorize(admin, tenant, registered_device, "positive-auth-1")
    assert authorization.status_code == 201
    token = authorization.data["enrollment_token"]
    assert token.startswith("supa1.")
    assert authorization["Cache-Control"] == "no-store"

    device_key, csr_pem = make_csr(registered_device.id)
    anonymous = APIClient()
    submission = _submit(anonymous, token, csr_pem, "positive-submit-1")
    assert submission.status_code == 202
    intent_id = submission.data["intent_id"]
    assert submission.data["status"] == EnrollmentIntentStatus.READY
    # The CSR digest is echoed so the caller can detect a mismatched submission.
    import hashlib

    assert submission.data["csr_sha256"] == hashlib.sha256(csr_pem).hexdigest()

    # Nothing is issued yet; the intent only becomes ISSUED after CA + profile validation.
    intent = DeviceIssuanceIntent.objects.get(pk=intent_id)
    assert intent.status == EnrollmentIntentStatus.READY
    assert not DeviceCredential.objects.filter(device=registered_device).exists()

    issuer = step_ca.build_issuer(tmp_path)
    verifier = step_ca.trust_verifier(tmp_path)
    result = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent_id, issuer=issuer, verifier=verifier
    )
    assert result.status == EnrollmentIntentStatus.BOUND
    assert result.bound_credential_id is not None
    assert len(step_ca.sign_calls) == 1

    credential = DeviceCredential.objects.get(pk=result.bound_credential_id)
    # The bound credential is PENDING until a trusted verifier activates it.
    assert credential.status == DeviceCredentialStatus.PENDING
    assert credential.device_id == registered_device.id

    # Token-scoped retrieval of the issued public chain.
    chain_response = anonymous.post(
        f"/api/v1/device-enrollment/submissions/{intent_id}/certificate-chain/",
        {"enrollment_token": token},
        format="json",
    )
    assert chain_response.status_code == 200
    assert chain_response["Cache-Control"] == "no-store"
    payload = chain_response.data
    assert payload["intent_id"] == str(intent_id)
    assert payload["device_id"] == str(registered_device.id)
    assert "PRIVATE KEY" not in str(payload)

    # Validate the issued leaf against the A3 device profile.
    leaf = x509.load_pem_x509_certificate(payload["certificate_pem"].encode("ascii"))
    assert leaf.fingerprint(hashes.SHA256()).hex() == payload["certificate_fingerprint"]
    assert payload["certificate_fingerprint"] == credential.certificate_fingerprint
    assert str(leaf.serial_number) == credential.certificate_serial_number

    common_names = leaf.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    assert len(common_names) == 1 and common_names[0].value == str(registered_device.id)

    san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert san.get_values_for_type(x509.UniformResourceIdentifier) == [
        f"urn:supa:device:{registered_device.id}"
    ]

    eku = leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    assert list(eku) == [ExtendedKeyUsageOID.CLIENT_AUTH]

    key_usage = leaf.extensions.get_extension_for_class(x509.KeyUsage).value
    assert key_usage.digital_signature is True
    assert not any(
        (
            key_usage.content_commitment,
            key_usage.key_encipherment,
            key_usage.data_encipherment,
            key_usage.key_agreement,
            key_usage.key_cert_sign,
            key_usage.crl_sign,
        )
    )

    # The leaf public key must match the CSR public key (device owns the private key).
    csr = x509.load_pem_x509_csr(csr_pem)
    leaf_pub = leaf.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    csr_pub = csr.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    assert leaf_pub == csr_pub
    assert isinstance(leaf.public_key(), ec.EllipticCurvePublicKey)

    # The chain terminates at the pinned synthetic root and verifies.
    chain = [x509.load_pem_x509_certificate(item.encode("ascii")) for item in payload["chain_pem"]]
    assert chain[-1].fingerprint(hashes.SHA256()) == step_ca.root.fingerprint(hashes.SHA256())
    assert StepCaTrustVerifier(tmp_path / "in-process-root.pem").verify_chain(
        certificate_pem=payload["certificate_pem"].encode("ascii"),
        chain_pem=tuple(item.encode("ascii") for item in payload["chain_pem"]),
    ) is True


def test_submission_idempotency_replay_returns_same_intent(
    platform_admin, tenant, registered_device
):
    admin = APIClient()
    admin.force_login(platform_admin)
    token = _authorize(admin, tenant, registered_device, "replay-auth").data["enrollment_token"]
    _key, csr_pem = make_csr(registered_device.id)

    anonymous = APIClient()
    first = _submit(anonymous, token, csr_pem, "replay-submit")
    replay = _submit(anonymous, token, csr_pem, "replay-submit")
    assert first.status_code == 202 and replay.status_code == 202
    assert first.data == replay.data
    assert DeviceIssuanceIntent.objects.filter(tenant=tenant).count() == 1


def test_token_cannot_be_reused_for_a_different_device_intent(
    platform_admin, tenant, registered_device
):
    admin = APIClient()
    admin.force_login(platform_admin)
    token = _authorize(admin, tenant, registered_device, "cross-device-auth").data[
        "enrollment_token"
    ]
    _key, csr_pem = make_csr(registered_device.id)
    anonymous = APIClient()
    submitted = _submit(anonymous, token, csr_pem, "cross-device-submit")
    assert submitted.status_code == 202

    # A different device's CSR cannot be attached to this token/intent.
    _other_key, other_csr = make_csr(uuid.uuid4())
    conflicting = _submit(anonymous, token, other_csr, "cross-device-submit-2")
    assert conflicting.status_code in (400, 403)
    assert DeviceIssuanceIntent.objects.filter(tenant=tenant).count() == 1

    # The token cannot retrieve a different intent's chain.
    foreign_intent = uuid.uuid4()
    foreign = anonymous.post(
        f"/api/v1/device-enrollment/submissions/{foreign_intent}/certificate-chain/",
        {"enrollment_token": token},
        format="json",
    )
    assert foreign.status_code == 404


def test_real_adapter_ambiguous_signing_is_fail_closed(
    platform_admin, tenant, registered_device, step_ca, tmp_path
):
    """The real adapter cannot bind on an ambiguous CA outcome; the chain stays closed."""
    admin = APIClient()
    admin.force_login(platform_admin)
    token = _authorize(admin, tenant, registered_device, "ambiguous-auth").data["enrollment_token"]
    _key, csr_pem = make_csr(registered_device.id)
    anonymous = APIClient()
    intent_id = _submit(anonymous, token, csr_pem, "ambiguous-submit").data["intent_id"]

    early = anonymous.post(
        f"/api/v1/device-enrollment/submissions/{intent_id}/certificate-chain/",
        {"enrollment_token": token},
        format="json",
    )
    # Not yet bound: the chain must NOT be retrievable.
    assert early.status_code == 403
    assert not DeviceCredential.objects.filter(device=registered_device).exists()

    step_ca.force_timeout = True
    issuer = step_ca.build_issuer(tmp_path)
    verifier = step_ca.trust_verifier(tmp_path)
    ambiguous = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent_id, issuer=issuer, verifier=verifier
    )
    assert ambiguous.status == EnrollmentIntentStatus.UNKNOWN
    # Fail-closed: no credential is bound while the CA outcome is unknown.
    assert not DeviceCredential.objects.filter(device=registered_device).exists()
    # Reconciliation cannot resolve an ambiguous step-ca signing request either.
    reconciled = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent_id, issuer=issuer, verifier=verifier
    )
    assert reconciled.status == EnrollmentIntentStatus.UNKNOWN
    assert not DeviceCredential.objects.filter(device=registered_device).exists()


def test_real_adapter_replay_is_idempotent_without_duplicate_credential(
    platform_admin, tenant, registered_device, step_ca, tmp_path
):
    """A completed issuance replays from the journal without a second CA call or credential."""
    admin = APIClient()
    admin.force_login(platform_admin)
    token = _authorize(admin, tenant, registered_device, "idem-auth").data["enrollment_token"]
    _key, csr_pem = make_csr(registered_device.id)
    anonymous = APIClient()
    intent_id = _submit(anonymous, token, csr_pem, "idem-submit").data["intent_id"]

    issuer = step_ca.build_issuer(tmp_path)
    verifier = step_ca.trust_verifier(tmp_path)
    first = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent_id, issuer=issuer, verifier=verifier
    )
    assert first.status == EnrollmentIntentStatus.BOUND
    assert len(step_ca.sign_calls) == 1

    replay = process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent_id, issuer=issuer, verifier=verifier
    )
    assert replay.status == EnrollmentIntentStatus.BOUND
    assert replay.bound_credential_id == first.bound_credential_id
    # No second signing call and no duplicate credential.
    assert len(step_ca.sign_calls) == 1
    assert DeviceCredential.objects.filter(device=registered_device).count() == 1


def test_cross_tenant_enrollment_is_denied(platform_admin, tenant, registered_device):
    admin = APIClient()
    admin.force_login(platform_admin)
    other_tenant = Tenant.objects.create(
        name="Other positive tenant",
        slug=f"other-positive-{uuid.uuid4().hex[:8]}",
        status=TenantStatus.ACTIVE,
    )
    # Authorizing a device under a tenant it is not assigned to must fail.
    denied = _authorize(admin, other_tenant, registered_device, "cross-tenant-auth")
    assert denied.status_code == 404
    assert not DeviceCredential.objects.filter(device=registered_device).exists()


def test_platform_admin_required_for_authorization(tenant_admin, tenant, registered_device):
    client = APIClient()
    client.force_login(tenant_admin)
    denied = _authorize(client, tenant, registered_device, "tenant-admin-auth")
    assert denied.status_code == 403
    assert not DeviceCredential.objects.filter(device=registered_device).exists()


def test_consumed_token_cannot_replay_and_expired_authorization_blocks_retrieval(
    platform_admin, tenant, registered_device, step_ca, tmp_path
):
    from django.utils import timezone

    admin = APIClient()
    admin.force_login(platform_admin)
    token = _authorize(admin, tenant, registered_device, "consume-auth").data["enrollment_token"]
    _key, csr_pem = make_csr(registered_device.id)
    anonymous = APIClient()
    assert _submit(anonymous, token, csr_pem, "consume-submit").status_code == 202

    # The token is single-use; a fresh idempotency key with the consumed token is refused.
    reused = _submit(anonymous, token, csr_pem, "consume-submit-2")
    assert reused.status_code == 403

    # Expire the authorization and confirm the chain is no longer retrievable.
    from platform_core.devices.models import DeviceEnrollmentAuthorization

    authorization = DeviceEnrollmentAuthorization.objects.get(tenant=tenant)
    authorization.expires_at = timezone.now() - timedelta(seconds=1)
    authorization.save(update_fields=("expires_at",))

    intent_id = DeviceIssuanceIntent.objects.get(tenant=tenant).id
    issuer = step_ca.build_issuer(tmp_path)
    verifier = step_ca.trust_verifier(tmp_path)
    process_issuance_intent(
        tenant_id=tenant.id, intent_id=intent_id, issuer=issuer, verifier=verifier
    )
    with pytest.raises(PermissionDenied):
        from platform_core.devices.enrollment import get_submitted_certificate_chain

        get_submitted_certificate_chain(intent_id=intent_id, token=token)
