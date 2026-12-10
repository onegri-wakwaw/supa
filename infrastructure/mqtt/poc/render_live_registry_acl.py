#!/usr/bin/env python3
"""Render live SUPA Registry authorization for the isolated A3 Mosquitto broker.

Only currently valid ACTIVE device credentials are eligible. The script can
render the whole active tenant state (used by ``physical.sh sync`` after a
revocation) or validate one issued device certificate before ``physical.sh
bind``. A revoked, expired, pending, unassigned, or mismatched certificate can
never produce a broker binding.
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
import uuid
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
    if len(san) != 1 or san.get_values_for_type(x509.UniformResourceIdentifier) != [
        f"urn:supa:device:{device_id}"
    ]:
        raise ValueError("certificate URI SAN does not exactly match the requested Registry device")
    public_key = certificate.public_key()
    if not isinstance(public_key, ec.EllipticCurvePublicKey) or not isinstance(
        public_key.curve, ec.SECP256R1
    ):
        raise ValueError("device certificate public key must be ECDSA P-256")
    if certificate.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
        raise ValueError("device certificate must not be a CA certificate")
    usage = certificate.extensions.get_extension_for_class(x509.KeyUsage).value
    if not usage.digital_signature or any(
        (
            usage.content_commitment,
            usage.key_encipherment,
            usage.data_encipherment,
            usage.key_agreement,
            usage.key_cert_sign,
            usage.crl_sign,
        )
    ):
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


def write_private_file(path: Path, content: str) -> None:
    destination = path.expanduser()
    parent = destination.parent.resolve()
    parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".supa-a3-", dir=parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, parent / destination.name)
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _require_runtime_registry_role() -> None:
    from django.db import connection

    expected_runtime_user = os.environ.get("POSTGRES_APP_USER", "").strip()
    if connection.vendor != "postgresql" or not expected_runtime_user:
        raise ValueError(
            "live Registry rendering requires PostgreSQL and explicit POSTGRES_APP_USER"
        )
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT current_user, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole "
            "FROM pg_roles WHERE rolname = current_user"
        )
        role = cursor.fetchone()
        cursor.execute("SHOW row_security")
        row_security = cursor.fetchone()[0]
        cursor.execute(
            "SELECT count(*) FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' "
            "AND c.relname = ANY(%s) "
            "AND pg_get_userbyid(c.relowner) = current_user",
            (
                [
                    "platform_core_device",
                    "platform_core_deviceassignment",
                    "platform_core_devicecredential",
                ],
            ),
        )
        owned_protected_tables = cursor.fetchone()[0]
    if (
        role is None
        or role[0] != expected_runtime_user
        or any(role[index] for index in (1, 2, 3, 4))
        or row_security != "on"
        or owned_protected_tables
    ):
        raise ValueError(
            "Registry connection must use the configured non-owner, non-superuser, "
            "NOBYPASSRLS runtime role with row_security enabled"
        )


def require_active_binding(bindings: str, fingerprint: str, device_id: uuid.UUID) -> None:
    """Fail unless the exact certificate fingerprint is in the ACTIVE binding set."""
    expected = f"{fingerprint.lower()} {device_id}"
    lines = {line.strip() for line in bindings.splitlines() if line.strip()}
    if expected not in lines:
        raise ValueError(
            "issued certificate is not a currently valid ACTIVE Registry credential "
            "for an active device assignment"
        )


def build_live_authorization(
    *, tenant_id: uuid.UUID, device_id: uuid.UUID | None, fingerprint: str | None
) -> tuple[str, str]:
    """Render ACTIVE-only ACL and fingerprint bindings for one tenant.

    When ``device_id`` is supplied, the exact issued certificate fingerprint must
    already be present in the ACTIVE binding set. This is the bind-time guard;
    the sync path omits it and renders the current authorization state, including
    an empty deny-all state after the last credential is revoked.
    """
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    repository_root = Path(__file__).resolve().parents[3]
    sys.path.insert(0, str(repository_root / "backend"))
    import django

    django.setup()
    from django.core.exceptions import ObjectDoesNotExist
    from django.db import transaction
    from platform_core.devices.mqtt_acl import (
        render_mqtt_device_acl,
        render_mqtt_device_certificate_bindings,
    )
    from platform_core.models import Tenant, TenantStatus
    from platform_core.tenants.services import tenant_database_scope

    _require_runtime_registry_role()

    with transaction.atomic():
        with tenant_database_scope(tenant_id):
            try:
                tenant = Tenant.objects.get(pk=tenant_id)
            except ObjectDoesNotExist as error:
                raise ValueError("selected Registry tenant is unavailable") from error
            if tenant.status != TenantStatus.ACTIVE:
                raise ValueError("selected Registry tenant is not active")
            acl = render_mqtt_device_acl(tenant=tenant)
            bindings = render_mqtt_device_certificate_bindings(tenant=tenant)

    if device_id is not None:
        if fingerprint is None:
            raise ValueError("a device certificate fingerprint is required for bind validation")
        require_active_binding(bindings, fingerprint, device_id)
    return acl, bindings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-id", type=uuid.UUID, required=True)
    parser.add_argument("--device-id", type=uuid.UUID)
    parser.add_argument("--device-certificate", type=Path)
    parser.add_argument("--acl-output", type=Path, required=True)
    parser.add_argument("--bindings-output", type=Path, required=True)
    args = parser.parse_args()

    if (args.device_id is None) != (args.device_certificate is None):
        parser.error("--device-id and --device-certificate must be supplied together")

    fingerprint = None
    if args.device_certificate is not None:
        fingerprint = validate_live_device_certificate(args.device_certificate, args.device_id)
    try:
        acl, bindings = build_live_authorization(
            tenant_id=args.tenant_id,
            device_id=args.device_id,
            fingerprint=fingerprint,
        )
    except ValueError as error:
        raise SystemExit(str(error)) from error

    write_private_file(args.acl_output, acl)
    write_private_file(args.bindings_output, bindings)
    if bindings.strip():
        print(f"ACTIVE Registry authorization rendered for tenant {args.tenant_id}")
    else:
        print(f"No ACTIVE credentials; deny-all authorization rendered for tenant {args.tenant_id}")
    if fingerprint is not None:
        print(f"Active credential SHA-256: {fingerprint}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
