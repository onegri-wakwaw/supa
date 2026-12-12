import json
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from platform_core.devices.enrollment import (
    DefinitiveIssuerRejection,
    ReconciliationOutcome,
    RevocationOutcome,
)
from platform_core.devices.step_ca import (
    StepCaConfig,
    StepCaIssuer,
    StepCaJournal,
    StepCaTrustVerifier,
)


class FakeProcessResult:
    returncode = 0
    stdout = "a" * 128


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload = json.dumps(payload).encode("utf-8")
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, _limit):
        return self.payload


@pytest.fixture
def test_ca(tmp_path):
    device_id = uuid.UUID("f31cba8c-2403-4abe-a21b-6f04f9e17c22")
    root_key = ec.generate_private_key(ec.SECP256R1())
    root_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "SUPA synthetic test root")])
    now = datetime.now(UTC)
    root = (
        x509.CertificateBuilder()
        .subject_name(root_name)
        .issuer_name(root_name)
        .public_key(root_key.public_key())
        .serial_number(1)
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
        .sign(root_key, hashes.SHA256())
    )
    root_pem = root.public_bytes(serialization.Encoding.PEM)
    root_path = tmp_path / "synthetic-root.pem"
    root_path.write_bytes(root_pem)
    password_path = tmp_path / "synthetic-password"
    password_path.write_text("test-only\n", encoding="utf-8")
    csr_key = ec.generate_private_key(ec.SECP256R1())
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, str(device_id))]))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.UniformResourceIdentifier(f"urn:supa:device:{device_id}")]
            ),
            critical=False,
        )
        .sign(csr_key, hashes.SHA256())
    )
    csr_pem = csr.public_bytes(serialization.Encoding.PEM)
    leaf = (
        x509.CertificateBuilder()
        .subject_name(csr.subject)
        .issuer_name(root.subject)
        .public_key(csr_key.public_key())
        .serial_number(123456789)
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(hours=12))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.UniformResourceIdentifier(f"urn:supa:device:{device_id}")]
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
    return {
        "device_id": device_id,
        "csr_pem": csr_pem,
        "leaf_pem": leaf.public_bytes(serialization.Encoding.PEM),
        "root": root,
        "root_pem": root_pem,
        "root_path": root_path,
        "password_path": password_path,
        "tmp_path": tmp_path,
    }


def make_config(test_ca, *, journal_path=None):
    return StepCaConfig(
        ca_url="https://localhost:9443/1.0",
        root_certificate_path=test_ca["root_path"],
        provisioner_name="poc-admin",
        provisioner_password_file=test_ca["password_path"],
        journal_path=journal_path or test_ca["tmp_path"] / "step-ca-journal.sqlite3",
    )


@pytest.mark.parametrize("lifetime", ["24h", "1381m"])
def test_step_ca_rejects_certificate_lifetime_above_a3_ceiling(test_ca, lifetime):
    with pytest.raises(ValueError, match="must not exceed 23h"):
        replace(make_config(test_ca), certificate_lifetime=lifetime)


def make_issuer(test_ca, urlopen, command_runner=None, journal=None):
    calls = []

    def runner(args, **kwargs):
        calls.append((args, kwargs))
        if command_runner is not None:
            return command_runner(args, **kwargs)
        return FakeProcessResult()

    issuer = StepCaIssuer(
        make_config(test_ca),
        urlopen=urlopen,
        command_runner=runner,
        journal=journal,
    )
    return issuer, calls


def test_step_ca_signs_csr_bound_public_certificate_once_and_verifies_chain(test_ca):
    posts = []

    def urlopen(request, **_kwargs):
        payload = json.loads(request.data)
        posts.append((request.full_url, payload))
        assert request.full_url == "https://localhost:9443/1.0/sign"
        assert payload["csr"] == test_ca["csr_pem"].decode("ascii")
        assert payload["ott"] == "a" * 128
        assert payload["notAfter"] == "23h"
        return FakeResponse(
            {
                "crt": test_ca["leaf_pem"].decode("ascii"),
                "ca": test_ca["root_pem"].decode("ascii"),
                "certChain": [
                    test_ca["leaf_pem"].decode("ascii"),
                    test_ca["root_pem"].decode("ascii"),
                ],
            },
            status=201,
        )

    issuer, token_calls = make_issuer(test_ca, urlopen)
    request_reference = uuid.uuid4()
    issued = issuer.issue(
        request_reference=request_reference,
        csr_pem=test_ca["csr_pem"],
        profile_version="supa-device-v1",
    )
    assert issued.certificate_pem == test_ca["leaf_pem"]
    assert issued.chain_pem == (test_ca["root_pem"],)
    assert issued.issuer_request_reference == request_reference
    assert issued.certificate_serial_number == "123456789"
    assert "PRIVATE KEY" not in issued.certificate_pem.decode("ascii")
    assert "PRIVATE KEY" not in "".join(pem.decode("ascii") for pem in issued.chain_pem)
    assert token_calls[0][0][1:3] == ["ca", "token"]
    san_index = token_calls[0][0].index("--san")
    assert token_calls[0][0][san_index + 1] == f"urn:supa:device:{test_ca['device_id']}"
    assert "--cnf-file" not in token_calls[0][0]
    assert len(posts) == 1

    replay = issuer.issue(
        request_reference=request_reference,
        csr_pem=test_ca["csr_pem"],
        profile_version="supa-device-v1",
    )
    assert replay == issued
    assert len(posts) == 1
    assert len(token_calls) == 1
    assert issuer.reconcile(request_reference=request_reference).outcome == ReconciliationOutcome.ISSUED
    verifier = StepCaTrustVerifier(test_ca["root_path"])
    assert verifier.verify_chain(
        certificate_pem=issued.certificate_pem,
        chain_pem=issued.chain_pem,
    ) is True


def test_step_ca_ambiguous_signing_response_is_never_blindly_retried(test_ca):
    calls = []

    def urlopen(_request, **_kwargs):
        calls.append("submit")
        raise TimeoutError("synthetic network timeout")

    issuer, token_calls = make_issuer(test_ca, urlopen)
    request_reference = uuid.uuid4()
    with pytest.raises(TimeoutError, match="ambiguous"):
        issuer.issue(
            request_reference=request_reference,
            csr_pem=test_ca["csr_pem"],
            profile_version="supa-device-v1",
        )
    assert issuer.reconcile(request_reference=request_reference).outcome == ReconciliationOutcome.UNKNOWN
    with pytest.raises(TimeoutError, match="ambiguous"):
        issuer.issue(
            request_reference=request_reference,
            csr_pem=test_ca["csr_pem"],
            profile_version="supa-device-v1",
        )
    assert calls == ["submit"]
    assert len(token_calls) == 1


def test_step_ca_rejects_reused_request_reference_with_changed_csr(test_ca):
    issuer, _token_calls = make_issuer(
        test_ca,
        lambda *_args, **_kwargs: pytest.fail("unexpected CA request"),
    )
    reference = uuid.uuid4()
    issuer.journal.claim_issuance(reference, "a" * 64, "supa-device-v1")
    with pytest.raises(ValueError, match="reused for different request content"):
        issuer.issue(
            request_reference=reference,
            csr_pem=test_ca["csr_pem"],
            profile_version="supa-device-v1",
        )


def test_step_ca_passive_revocation_is_recorded_but_never_claims_active_invalidation(test_ca):
    posts = []

    def urlopen(request, **_kwargs):
        payload = json.loads(request.data)
        posts.append((request.full_url, payload))
        return FakeResponse({"status": "ok"}, status=200)

    issuer, token_calls = make_issuer(test_ca, urlopen)
    reference = uuid.uuid4()
    result = issuer.revoke(
        issuer_reference=issuer.issuer_reference,
        certificate_reference="123456789",
        revocation_reference=reference,
    )
    assert result.outcome == RevocationOutcome.CONFIRMED
    assert posts[0][0] == "https://localhost:9443/1.0/revoke"
    assert posts[0][1]["passive"] is True
    assert token_calls[0][0][3:5] == ["123456789", "--revoke"]
    assert issuer.reconcile_revocation(
        issuer_reference=issuer.issuer_reference,
        certificate_reference="123456789",
        revocation_reference=reference,
    ).outcome == RevocationOutcome.CONFIRMED
    replay = issuer.revoke(
        issuer_reference=issuer.issuer_reference,
        certificate_reference="123456789",
        revocation_reference=reference,
    )
    assert replay.outcome == RevocationOutcome.CONFIRMED
    assert len(posts) == 1


def test_step_ca_unknown_revocation_is_only_reconciled(test_ca):
    posts = []

    def urlopen(_request, **_kwargs):
        posts.append("submitted")
        raise TimeoutError("synthetic network timeout")

    issuer, _token_calls = make_issuer(test_ca, urlopen)
    reference = uuid.uuid4()
    target = {
        "issuer_reference": issuer.issuer_reference,
        "certificate_reference": "123456789",
        "revocation_reference": reference,
    }
    assert issuer.revoke(**target).outcome == RevocationOutcome.UNKNOWN
    assert issuer.reconcile_revocation(**target).outcome == RevocationOutcome.UNKNOWN
    assert issuer.revoke(**target).outcome == RevocationOutcome.UNKNOWN
    assert posts == ["submitted"]


def test_step_ca_rejects_non_device_csr_before_token_creation(test_ca):
    runner_calls = []
    issuer, _token_calls = make_issuer(
        test_ca,
        lambda *_args, **_kwargs: pytest.fail("unexpected CA request"),
        command_runner=lambda args, **kwargs: (runner_calls.append(args), FakeProcessResult())[1],
    )
    request_reference = uuid.uuid4()
    with pytest.raises(DefinitiveIssuerRejection):
        issuer.issue(
            request_reference=request_reference,
            csr_pem=b"not-a-csr",
            profile_version="supa-device-v1",
        )
    assert runner_calls == []


def test_step_ca_rejects_valid_csr_with_wrong_device_profile_before_token_creation(test_ca):
    other_device_id = uuid.uuid4()
    key = ec.generate_private_key(ec.SECP256R1())
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(
            x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, str(test_ca["device_id"]))])
        )
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.UniformResourceIdentifier(f"urn:supa:device:{other_device_id}")]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    runner_calls = []
    issuer, _token_calls = make_issuer(
        test_ca,
        lambda *_args, **_kwargs: pytest.fail("unexpected CA request"),
        command_runner=lambda args, **kwargs: (runner_calls.append(args), FakeProcessResult())[1],
    )
    with pytest.raises(DefinitiveIssuerRejection, match="device certificate profile"):
        issuer.issue(
            request_reference=uuid.uuid4(),
            csr_pem=csr.public_bytes(serialization.Encoding.PEM),
            profile_version="supa-device-v1",
        )
    assert runner_calls == []


def test_step_ca_journal_is_private_and_shared_between_instances(test_ca):
    journal_path = test_ca["tmp_path"] / "shared" / "journal.sqlite3"
    first = StepCaJournal(journal_path)
    second = StepCaJournal(journal_path)
    reference = uuid.uuid4()
    assert first.claim_issuance(reference, "b" * 64, "supa-device-v1")[2] is True
    state, response, created = second.claim_issuance(reference, "b" * 64, "supa-device-v1")
    assert (state, response, created) == ("submitting", None, False)
    assert journal_path.stat().st_mode & 0o777 == 0o600
    assert journal_path.parent.stat().st_mode & 0o077 == 0


def test_step_ca_configuration_rejects_plaintext_and_credential_urls(test_ca):
    config = make_config(test_ca)
    with pytest.raises(ValueError, match="trusted HTTPS"):
        StepCaConfig(
            **{**config.__dict__, "ca_url": "http://localhost:9443/1.0"}
        )
    with pytest.raises(ValueError, match="trusted HTTPS"):
        StepCaConfig(
            **{**config.__dict__, "ca_url": "https://user:password@localhost:9443/1.0"}
        )
