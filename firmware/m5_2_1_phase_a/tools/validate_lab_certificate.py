#!/usr/bin/env python3
"""Validate a disposable SUPA device certificate and its complete CA chain."""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from validate_csr_profile import validate_csr_profile


def _require_validity(cert: x509.Certificate, now: datetime, label: str) -> None:
    if cert.not_valid_before_utc > now or cert.not_valid_after_utc < now:
        raise ValueError(f"{label} is not currently valid")


def validate_lab_certificate(
    csr_pem: bytes,
    certificate_pem: bytes,
    intermediate_pem: bytes,
    root_pem: bytes,
    expected_device_id: str,
    *,
    now: datetime | None = None,
    max_validity: timedelta = timedelta(hours=24),
) -> x509.Certificate:
    """Verify chain, device identity, key binding, client-only EKU and lifetime."""
    if now is None:
        now = datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("validation time must be timezone-aware")
    if max_validity <= timedelta(0):
        raise ValueError("maximum validity must be positive")

    csr = validate_csr_profile(csr_pem, expected_device_id)
    try:
        certificate = x509.load_pem_x509_certificate(certificate_pem)
        intermediate = x509.load_pem_x509_certificate(intermediate_pem)
        root = x509.load_pem_x509_certificate(root_pem)
    except ValueError as error:
        raise ValueError("certificate chain contains invalid PEM") from error

    _require_validity(certificate, now, "device certificate")
    _require_validity(intermediate, now, "intermediate CA")
    _require_validity(root, now, "root CA")

    try:
        certificate.verify_directly_issued_by(intermediate)
        intermediate.verify_directly_issued_by(root)
        root.verify_directly_issued_by(root)
    except (InvalidSignature, ValueError) as error:
        raise ValueError("certificate chain signature/issuer validation failed") from error

    if certificate.issuer != intermediate.subject:
        raise ValueError("device certificate issuer does not match the supplied intermediate")
    if intermediate.issuer != root.subject:
        raise ValueError("intermediate issuer does not match the supplied root")

    for ca_cert, label in ((intermediate, "intermediate"), (root, "root")):
        try:
            constraints = ca_cert.extensions.get_extension_for_class(
                x509.BasicConstraints
            ).value
        except x509.ExtensionNotFound as error:
            raise ValueError(f"{label} CA is missing BasicConstraints") from error
        if not constraints.ca:
            raise ValueError(f"{label} certificate is not a CA")
        try:
            ca_usage = ca_cert.extensions.get_extension_for_class(x509.KeyUsage).value
        except x509.ExtensionNotFound as error:
            raise ValueError(f"{label} CA is missing KeyUsage") from error
        if not ca_usage.key_cert_sign:
            raise ValueError(f"{label} CA cannot sign certificates")

    try:
        leaf_constraints = certificate.extensions.get_extension_for_class(
            x509.BasicConstraints
        ).value
    except x509.ExtensionNotFound as error:
        raise ValueError("device certificate is missing BasicConstraints") from error
    if leaf_constraints.ca:
        raise ValueError("device certificate must not be a CA")

    common_names = certificate.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    if len(common_names) != 1 or common_names[0].value != expected_device_id:
        raise ValueError("device certificate CN does not match the expected UUID")

    try:
        san = certificate.extensions.get_extension_for_class(
            x509.SubjectAlternativeName
        ).value
    except x509.ExtensionNotFound as error:
        raise ValueError("device certificate is missing SAN") from error
    uris = san.get_values_for_type(x509.UniformResourceIdentifier)
    if len(san) != 1 or uris != [f"urn:supa:device:{expected_device_id}"]:
        raise ValueError("device certificate must contain exactly the expected SUPA URI SAN")

    public_key = certificate.public_key()
    if not isinstance(public_key, ec.EllipticCurvePublicKey) or public_key.curve.name != "secp256r1":
        raise ValueError("device certificate public key must be ECDSA P-256")
    csr_public = csr.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    cert_public = public_key.public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    if csr_public != cert_public:
        raise ValueError("device certificate public key does not match the firmware CSR")

    try:
        eku = certificate.extensions.get_extension_for_class(
            x509.ExtendedKeyUsage
        ).value
    except x509.ExtensionNotFound as error:
        raise ValueError("device certificate is missing ExtendedKeyUsage") from error
    if list(eku) != [ExtendedKeyUsageOID.CLIENT_AUTH]:
        raise ValueError("device certificate EKU must be clientAuth only")

    try:
        key_usage = certificate.extensions.get_extension_for_class(
            x509.KeyUsage
        ).value
    except x509.ExtensionNotFound as error:
        raise ValueError("device certificate is missing KeyUsage") from error
    if not key_usage.digital_signature or any((
        key_usage.content_commitment,
        key_usage.key_encipherment,
        key_usage.data_encipherment,
        key_usage.key_agreement,
        key_usage.key_cert_sign,
        key_usage.crl_sign,
    )):
        raise ValueError("device certificate KeyUsage must be digitalSignature only")

    lifetime = certificate.not_valid_after_utc - certificate.not_valid_before_utc
    if lifetime > max_validity:
        raise ValueError(
            f"device certificate lifetime exceeds {max_validity.total_seconds() / 3600:g} hours"
        )
    return certificate


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csr", required=True, type=Path)
    parser.add_argument("--certificate", required=True, type=Path)
    parser.add_argument("--intermediate", required=True, type=Path)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--device-id", required=True)
    parser.add_argument("--max-validity-hours", type=float, default=24.0)
    args = parser.parse_args()
    try:
        certificate = validate_lab_certificate(
            args.csr.read_bytes(),
            args.certificate.read_bytes(),
            args.intermediate.read_bytes(),
            args.root.read_bytes(),
            args.device_id,
            max_validity=timedelta(hours=args.max_validity_hours),
        )
    except (OSError, ValueError, InvalidSignature) as error:
        print(f"Device certificate validation failed: {error}", file=sys.stderr)
        return 1
    print(
        "Device certificate valid: chain, CN, URI SAN, ECDSA P-256 key match, "
        "digitalSignature, clientAuth-only EKU, and validity window."
    )
    print(f"subject={certificate.subject.rfc4514_string()}")
    print(f"not_after={certificate.not_valid_after_utc.isoformat()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
