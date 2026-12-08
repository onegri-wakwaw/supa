#!/usr/bin/env python3
"""Render one physical A3 device's broker ACL from the live SUPA Device Registry."""
from __future__ import annotations
import argparse, os, sys, tempfile, uuid
from datetime import UTC, datetime
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID, SignatureAlgorithmOID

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
    if certificate.signature_algorithm_oid != SignatureAlgorithmOID.ECDSA_WITH_SHA256:
        raise ValueError("device certificate signature must use ECDSA with SHA-256")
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

def build_physical_a3_acl(*, tenant_id: uuid.UUID, device_id: uuid.UUID,
                           certificate_fingerprint: str) -> tuple[str, str]:
    """Render a narrow pre-activation ACL from one pending live Registry credential.

    This is only for the isolated A3 possession/mTLS proof. It does not activate
    the credential or replace the normal ACTIVE-only production ACL renderer.
    """
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    repository_root = Path(__file__).resolve().parents[3]
    sys.path.insert(0, str(repository_root / "backend"))
    import django
    django.setup()
    from django.core.exceptions import ObjectDoesNotExist
    from django.utils import timezone
    from platform_core.devices.models import (
        Device, DeviceAssignment, DeviceAssignmentStatus, DeviceCredential,
        DeviceCredentialStatus, DeviceLifecycleStatus,
    )
    from platform_core.devices.services import device_row_scope
    from platform_core.models import Tenant, TenantStatus
    from platform_core.tenants.services import tenant_database_scope

    now = timezone.now()
    with tenant_database_scope(tenant_id):
        try:
            tenant = Tenant.objects.get(pk=tenant_id)
            assignment = DeviceAssignment.objects.get(
                tenant_id=tenant_id, device_id=device_id, status=DeviceAssignmentStatus.ACTIVE
            )
        except ObjectDoesNotExist as error:
            raise ValueError("device has no exact active assignment in the selected tenant") from error
        if tenant.status != TenantStatus.ACTIVE:
            raise ValueError("selected Registry tenant is not active")
        with device_row_scope(device_id):
            try:
                device = Device.objects.get(pk=device_id)
            except Device.DoesNotExist as error:
                raise ValueError("Registry device is unavailable") from error
            if device.lifecycle_status not in {
                DeviceLifecycleStatus.PENDING_REGISTRATION,
                DeviceLifecycleStatus.PROVISIONING,
                DeviceLifecycleStatus.ACTIVE,
            }:
                raise ValueError("Registry device lifecycle is not eligible for A3 enrollment")
            credentials = DeviceCredential.objects.filter(
                device_id=device_id,
                status=DeviceCredentialStatus.PENDING,
                revoked_at__isnull=True,
                valid_from__lte=now,
                expires_at__gt=now,
            )
            try:
                credential = credentials.get(certificate_fingerprint=certificate_fingerprint)
            except DeviceCredential.DoesNotExist as error:
                raise ValueError(
                    "issued certificate is not the matching, currently valid PENDING Registry credential"
                ) from error
            if credentials.count() != 1:
                raise ValueError("device has multiple current PENDING credentials; refusing ambiguous broker binding")

    # A pending credential gets only its own telemetry/heartbeat/status publish
    # and command/configuration subscribe rights during this isolated proof.
    root = f"platform/{tenant_id}/devices/{device_id}"
    acl = "\n".join((
        f"user {device_id}",
        f"topic write {root}/telemetry",
        f"topic write {root}/heartbeat",
        f"topic write {root}/status",
        f"topic read {root}/command",
        f"topic read {root}/configuration",
        f"topic write {root}/command_ack",
        "",
    ))
    return acl, f"{credential.certificate_fingerprint.lower()} {device_id}\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-id", type=uuid.UUID, required=True)
    parser.add_argument("--device-id", type=uuid.UUID, required=True)
    parser.add_argument("--device-certificate", type=Path, required=True)
    parser.add_argument("--acl-output", type=Path, required=True)
    parser.add_argument("--bindings-output", type=Path, required=True)
    args = parser.parse_args()
    fingerprint = validate_live_device_certificate(args.device_certificate, args.device_id)
    try:
        acl, binding = build_physical_a3_acl(
            tenant_id=args.tenant_id, device_id=args.device_id,
            certificate_fingerprint=fingerprint,
        )
    except ValueError as error:
        raise SystemExit(str(error)) from error
    write_private_file(args.acl_output, acl)
    write_private_file(args.bindings_output, binding)
    print(f"Pre-activation A3 ACL rendered from Registry for device {args.device_id}")
    print(f"Pending credential SHA-256: {fingerprint}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
