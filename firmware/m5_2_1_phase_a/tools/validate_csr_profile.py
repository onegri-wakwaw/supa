#!/usr/bin/env python3
"""Validate the SUPA device CSR identity and cryptographic profile."""

from __future__ import annotations
import argparse
import re
import sys
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID, SignatureAlgorithmOID

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")

def validate_csr_profile(csr_pem: bytes, expected_device_id: str, expected_public_key_pem: bytes | None = None) -> x509.CertificateSigningRequest:
    if not UUID_RE.fullmatch(expected_device_id):
        raise ValueError("expected device ID must be a canonical lowercase UUID")
    try:
        csr = x509.load_pem_x509_csr(csr_pem)
    except ValueError as error:
        raise ValueError("CSR is not valid PEM/DER") from error
    if not csr.is_signature_valid:
        raise ValueError("CSR signature is invalid")
    common_names = csr.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    if len(common_names) != 1 or common_names[0].value != expected_device_id:
        raise ValueError("CSR subject CN does not match the expected device UUID")
    public_key = csr.public_key()
    if not isinstance(public_key, ec.EllipticCurvePublicKey) or public_key.curve.name != "secp256r1":
        raise ValueError("CSR public key must use ECDSA P-256 / secp256r1")
    if csr.signature_algorithm_oid != SignatureAlgorithmOID.ECDSA_WITH_SHA256 or not isinstance(csr.signature_hash_algorithm, hashes.SHA256):
        raise ValueError("CSR signature algorithm must be ECDSA with SHA-256")
    try:
        san = csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound as error:
        raise ValueError("CSR is missing the SAN extension") from error
    uris = san.get_values_for_type(x509.UniformResourceIdentifier)
    if uris != [f"urn:supa:device:{expected_device_id}"]:
        raise ValueError("CSR must contain exactly the expected SUPA device SAN URI")
    if expected_public_key_pem is not None:
        expected_key = serialization.load_pem_public_key(expected_public_key_pem)
        expected_der = expected_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        actual_der = public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        if actual_der != expected_der:
            raise ValueError("CSR public key does not match the expected local key")
    return csr

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csr", required=True, type=Path)
    parser.add_argument("--device-id", required=True)
    parser.add_argument("--public-key", type=Path, help="optional PEM public key; never provide a private key")
    args = parser.parse_args()
    try:
        public_key = args.public_key.read_bytes() if args.public_key else None
        csr = validate_csr_profile(args.csr.read_bytes(), args.device_id, public_key)
    except (OSError, ValueError) as error:
        print(f"CSR validation failed: {error}", file=sys.stderr)
        return 1
    print("CSR profile valid: CN, SAN URI, ECDSA P-256, ECDSA-SHA256, signature verified; " + csr.subject.rfc4514_string())
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
