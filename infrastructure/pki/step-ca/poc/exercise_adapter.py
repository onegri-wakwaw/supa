#!/usr/bin/env python3
"""Exercise the SUPA step-ca adapter against the isolated disposable CA.

This is software evidence only. It generates a disposable in-memory P-256 key
and a synthetic host CSR; it does not use the ESP32 or claim physical-device
interoperability.
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[3]
sys.path.insert(0, str(REPO_ROOT / "backend"))
sys.path.insert(0, str(REPO_ROOT / "firmware" / "m5_2_1_phase_a" / "tools"))


def build_csr(device_id: str) -> tuple[bytes, object]:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, device_id)]))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.UniformResourceIdentifier(f"urn:supa:device:{device_id}")]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    return csr.public_bytes(serialization.Encoding.PEM), key


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=HERE / "state")
    parser.add_argument("--ca-url", default="https://localhost:19443/1.0")
    parser.add_argument("--step-cli", default=os.environ.get("SUPA_STEP_CA_CLI", "step"))
    parser.add_argument("--provisioner", default="admin")
    parser.add_argument("--device-id", default=str(uuid.uuid4()))
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args()

    root_path = args.state / "certs" / "root_ca.crt"
    password_path = args.state / "secrets" / "provisioner-password"
    for path, label in ((root_path, "root certificate"), (password_path, "provisioner password")):
        if not path.is_file():
            parser.error(f"{label} is missing: {path} (run setup.sh first)")
    try:
        uuid.UUID(args.device_id)
    except ValueError:
        parser.error("--device-id must be a UUID")

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    os.environ.setdefault("DJANGO_DB_ENGINE", "django.db.backends.sqlite3")

    with tempfile.TemporaryDirectory(prefix="supa-step-ca-exercise-") as temporary:
        os.environ["DJANGO_DB_NAME"] = str(Path(temporary) / "adapter-exercise.sqlite3")
        import django

        django.setup()

        from platform_core.devices.step_ca import StepCaConfig, StepCaIssuer, StepCaTrustVerifier
        from validate_lab_certificate import validate_lab_certificate_chain
        from platform_core.devices.enrollment import MAX_DEVICE_CHAIN_CERTIFICATES

        csr_pem, key = build_csr(args.device_id)
        config = StepCaConfig(
            ca_url=args.ca_url,
            root_certificate_path=root_path,
            provisioner_name=args.provisioner,
            provisioner_password_file=password_path,
            journal_path=Path(temporary) / "step-ca-journal.sqlite3",
            cli_command=(args.step_cli,),
            timeout_seconds=args.timeout,
        )
        issuer = StepCaIssuer(config)

        request_reference = uuid.uuid4()
        issued = issuer.issue(
            request_reference=request_reference,
            csr_pem=csr_pem,
            profile_version="supa-device-v1",
        )
        certificate = validate_lab_certificate_chain(
            csr_pem,
            issued.certificate_pem,
            list(issued.chain_pem),
            args.device_id,
        )
        # Prove the backend trust verifier accepts the real CA chain and that the
        # issued chain is within the A3 firmware bound (root + up to two intermediates).
        verifier = StepCaTrustVerifier(root_path)
        if not verifier.verify_chain(
            certificate_pem=issued.certificate_pem, chain_pem=issued.chain_pem
        ):
            raise SystemExit("backend trust verifier rejected the issued real-CA chain")
        if len(issued.chain_pem) > MAX_DEVICE_CHAIN_CERTIFICATES:
            raise SystemExit("issued chain exceeds the A3 firmware certificate-chain bound")
        print(
            f"issued serial={issued.certificate_serial_number} chain={len(issued.chain_pem)} "
            f"(<= {MAX_DEVICE_CHAIN_CERTIFICATES} CA certificates)"
        )
        print("backend trust verifier: OK (real CA root pinned, TLS trust validated)")
        print(
            "profile valid: "
            f"subject={certificate.subject.rfc4514_string()} "
            f"lifetime={certificate.not_valid_after_utc - certificate.not_valid_before_utc}"
        )

        replay = issuer.issue(
            request_reference=request_reference,
            csr_pem=csr_pem,
            profile_version="supa-device-v1",
        )
        if replay.certificate_pem != issued.certificate_pem:
            raise SystemExit("idempotent replay returned a different certificate")
        print("idempotent replay returned the same certificate")

        revocation_reference = uuid.uuid4()
        revoked = issuer.revoke(
            issuer_reference=issued.issuer_reference,
            certificate_reference=issued.certificate_reference,
            revocation_reference=revocation_reference,
        )
        print(f"revoke={revoked.outcome.value}")
        reconciled = issuer.reconcile_revocation(
            issuer_reference=issued.issuer_reference,
            certificate_reference=issued.certificate_reference,
            revocation_reference=revocation_reference,
        )
        print(f"reconcile_revocation={reconciled.outcome.value}")
        if revoked.outcome.value != "confirmed" or reconciled.outcome.value != "confirmed":
            return 1

        # Keep the key referenced until the process exits; it is never serialized.
        del key
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
