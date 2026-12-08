#!/usr/bin/env python3
"""Render one physical A3 device's broker ACL from the live SUPA Device Registry."""
from __future__ import annotations
import argparse, os, sys, tempfile, uuid
from datetime import UTC, datetime
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

def validate_live_device_certificate(certificate_path: Path, device_id: uuid.UUID) -> str:
    certificate = x509.load_pem_x509_certificate(certificate_path.read_bytes())
    common_names = certificate.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    if len(common_names) != 1 or common_names[0].value != str(device_id):
        raise ValueError("certificate CN does not match the requested Registry device UUID")
    san = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    if san.get_values_for_type(x509.UniformResourceIdentifier) != [f"urn:supa:device:{device_id}"]:
        raise ValueError("certificate URI SAN does not exactly match the requested Registry device")
    public_key = certificate.public_key()
    if not isinstance(public_key, ec.EllipticCurvePublicKey) or not isinstance(public_key.curve, ec.SECP256R1):
        raise ValueError("device certificate public key must be ECDSA P-256")
    if certificate.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
        raise ValueError("device certificate must not be a CA certificate")
    usage = certificate.extensions.get_extension_for_class(x509.KeyUsage).value
    if not usage.digital_signature or any((usage.content_commitment, usage.key_encipherment,
        usage.data_encipherment, usage.key_agreement, usage.key_cert_sign, usage.crl_sign)):
        raise ValueError("device certificate KeyUsage must be digitalSignature only")
    eku = certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    if list(eku) != [ExtendedKeyUsageOID.CLIENT_AUTH]:
        raise ValueError("device certificate EKU must contain clientAuth only")
    now = datetime.now(UTC)
    if certificate.not_valid_before_utc > now or certificate.not_valid_after_utc <= now:
        raise ValueError("device certificate is not currently valid")
    return certificate.fingerprint(hashes.SHA256()).hex()

def select_registry_material(acl_text: str, bindings_text: str, *, device_id: uuid.UUID,
                             expected_fingerprint: str) -> tuple[str, str]:
    blocks, current = [], []
    for line in acl_text.splitlines():
        if line.startswith("user "):
            if current: blocks.append(current)
            current = [line]
        elif current: current.append(line)
    if current: blocks.append(current)
    matches = [block for block in blocks if block[0] == f"user {device_id}"]
    if len(matches) != 1 or not any(line.startswith("topic ") for line in matches[0][1:]):
        raise ValueError("Registry did not render exactly one non-empty ACL for the device")
    selected_acl = "\n".join(matches[0]).rstrip() + "\n"
    bindings = []
    for line in bindings_text.splitlines():
        fields = line.split()
        if len(fields) != 2 or len(fields[0]) != 64 or any(c not in "0123456789abcdefABCDEF" for c in fields[0]):
            raise ValueError("Registry emitted a malformed certificate binding")
        bindings.append((fields[0].lower(), fields[1]))
    device_bindings = [item for item in bindings if item[1] == str(device_id)]
    if len(device_bindings) != 1 or device_bindings[0][0] != expected_fingerprint:
        raise ValueError("active Registry credential fingerprint does not match the supplied leaf")
    if sum(1 for fingerprint, _owner in bindings if fingerprint == expected_fingerprint) != 1:
        raise ValueError("certificate fingerprint is not uniquely bound in the Registry")
    return selected_acl, f"{expected_fingerprint} {device_id}\n"

def write_private_file(path: Path, content: str) -> None:
    destination = path.expanduser()
    parent = destination.parent.resolve()
    parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".supa-a3-", dir=parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, parent / destination.name)
    except BaseException:
        try: os.close(fd)
        except OSError: pass
        try: os.unlink(temporary)
        except OSError: pass
        raise

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-id", type=uuid.UUID, required=True)
    parser.add_argument("--device-id", type=uuid.UUID, required=True)
    parser.add_argument("--device-certificate", type=Path, required=True)
    parser.add_argument("--acl-output", type=Path, required=True)
    parser.add_argument("--bindings-output", type=Path, required=True)
    args = parser.parse_args()
    fingerprint = validate_live_device_certificate(args.device_certificate, args.device_id)
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    repository_root = Path(__file__).resolve().parents[3]
    sys.path.insert(0, str(repository_root / "backend"))
    import django
    django.setup()
    from django.core.exceptions import ObjectDoesNotExist
    from django.utils import timezone
    from platform_core.devices.mqtt_acl import render_mqtt_device_acl, render_mqtt_device_certificate_bindings
    from platform_core.models import Tenant, TenantStatus
    from platform_core.tenants.services import tenant_database_scope
    with tenant_database_scope(args.tenant_id):
        try: tenant = Tenant.objects.get(pk=args.tenant_id)
        except ObjectDoesNotExist as error:
            raise SystemExit("requested tenant does not exist in the configured Registry database") from error
    if tenant.status != TenantStatus.ACTIVE:
        raise SystemExit("requested tenant is not active in the Device Registry")
    now = timezone.now()
    try:
        acl, binding = select_registry_material(
            render_mqtt_device_acl(tenant=tenant, now=now),
            render_mqtt_device_certificate_bindings(tenant=tenant, now=now),
            device_id=args.device_id, expected_fingerprint=fingerprint)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    write_private_file(args.acl_output, acl)
    write_private_file(args.bindings_output, binding)
    print(f"Registry ACL rendered for device {args.device_id} in tenant {args.tenant_id}")
    print(f"Active certificate SHA-256: {fingerprint}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
