#!/usr/bin/env python3
"""Seed an isolated Django Registry DB and render its Mosquitto ACL for the POC."""
from __future__ import annotations

import argparse
import os
import sys
import uuid
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "backend"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True,
                        help="new disposable SQLite database path (must not already exist)")
    parser.add_argument("--tenant-a", type=uuid.UUID, required=True)
    parser.add_argument("--tenant-b", type=uuid.UUID, required=True)
    parser.add_argument("--device-a", type=uuid.UUID, required=True)
    parser.add_argument("--device-b", type=uuid.UUID, required=True)
    parser.add_argument("--certificate-a", type=Path)
    parser.add_argument("--certificate-b", type=Path)
    parser.add_argument("--revoke-device", type=uuid.UUID,
                        help="mark this fixture device's Registry certificate credential revoked")
    parser.add_argument("--output", type=Path, required=True,
                        help="rendered Mosquitto ACL file")
    parser.add_argument("--bindings-output", type=Path, required=True,
                        help="rendered certificate-fingerprint-to-device map")
    args = parser.parse_args()

    if not args.database.parent.is_dir():
        parser.error("--database parent directory must already exist")
    if args.revoke_device is None:
        if args.database.exists():
            parser.error("--database must be a new disposable file; refusing to modify existing data")
        if not args.certificate_a or not args.certificate_a.is_file():
            parser.error("--certificate-a must name an existing fixture certificate")
        if not args.certificate_b or not args.certificate_b.is_file():
            parser.error("--certificate-b must name an existing fixture certificate")
    elif not args.database.is_file():
        parser.error("--revoke-device requires the existing disposable Registry database")

    # Override Django's repository-local default explicitly. The caller passes a
    # fresh path under mktemp; this script never opens backend/db.sqlite3.
    os.environ["DJANGO_DB_ENGINE"] = "django.db.backends.sqlite3"
    os.environ["DJANGO_DB_NAME"] = str(args.database.resolve())
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"

    import django
    django.setup()

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from django.core.management import call_command
    from django.utils import timezone

    from platform_core.devices.mqtt_acl import (
        render_mqtt_device_acl,
        render_mqtt_device_certificate_bindings,
    )
    from platform_core.devices.models import (
        Device,
        DeviceAssignment,
        DeviceAssignmentStatus,
        DeviceCredential,
        DeviceCredentialStatus,
        DeviceLifecycleStatus,
    )
    from platform_core.models import Tenant, TenantStatus, User

    if args.revoke_device is None:
        call_command("migrate", verbosity=0, interactive=False)
        actor = User.objects.create_user(email="mqtt-poc-registry@example.test")
        tenants = []
        for suffix, tenant_id in (("a", args.tenant_a), ("b", args.tenant_b)):
            tenants.append(
                Tenant.objects.create(
                    id=tenant_id,
                    name=f"Disposable MQTT tenant {suffix.upper()}",
                    slug=f"mqtt-poc-{suffix}",
                    status=TenantStatus.ACTIVE,
                )
            )

        for tenant, device_id, certificate_path in (
            (tenants[0], args.device_a, args.certificate_a),
            (tenants[1], args.device_b, args.certificate_b),
        ):
            certificate = x509.load_pem_x509_certificate(certificate_path.read_bytes())
            device = Device.objects.create(
                id=device_id,
                device_identifier=str(device_id),
                device_type="disposable_mqtt_test_device",
                lifecycle_status=DeviceLifecycleStatus.ACTIVE,
            )
            DeviceAssignment.objects.create(
                device=device,
                tenant=tenant,
                assigned_by=actor,
                status=DeviceAssignmentStatus.ACTIVE,
            )
            DeviceCredential.objects.create(
                device=device,
                certificate_serial_number=str(certificate.serial_number),
                certificate_fingerprint=certificate.fingerprint(hashes.SHA256()).hex(),
                issuer_reference="poc://temporary-test-ca",
                valid_from=certificate.not_valid_before_utc,
                expires_at=certificate.not_valid_after_utc,
                status=DeviceCredentialStatus.ACTIVE,
            )
    else:
        credential = DeviceCredential.objects.get(
            device_id=args.revoke_device,
            status=DeviceCredentialStatus.ACTIVE,
        )
        credential.status = DeviceCredentialStatus.REVOKED
        credential.revoked_at = timezone.now()
        credential.save(update_fields=("status", "revoked_at"))
        tenants = [Tenant.objects.get(pk=args.tenant_a), Tenant.objects.get(pk=args.tenant_b)]

    now = timezone.now()
    acl = "".join(render_mqtt_device_acl(tenant=tenant, now=now) for tenant in tenants)
    binding_lines = [
        line
        for tenant in tenants
        for line in render_mqtt_device_certificate_bindings(tenant=tenant, now=now).splitlines()
    ]
    # A fingerprint must never authorize two identities, even across tenants.
    owners: dict[str, str] = {}
    for line in binding_lines:
        fingerprint, device_id = line.split(" ")
        if owners.setdefault(fingerprint, device_id) != device_id:
            raise SystemExit("Refusing to render a fingerprint bound to multiple devices")
    args.output.write_text(acl, encoding="utf-8")
    args.bindings_output.write_text(
        "\n".join(binding_lines) + ("\n" if binding_lines else ""), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
