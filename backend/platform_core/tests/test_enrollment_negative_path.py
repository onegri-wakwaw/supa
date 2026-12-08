"""Negative-path enrollment security tests (disposable, no hardware).

Every test here must prove that an invalid identity, assignment, token, or CSR
never results in a bound credential or a durable issuance intent. These tests
use the Django test database and ephemeral in-memory keys only.
"""
from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID
from django.utils import timezone
from rest_framework.test import APIClient

from platform_core.devices.models import (
    DeviceCredential,
    DeviceEnrollmentAuthorization,
    DeviceIssuanceIntent,
)
from platform_core.devices.services import register_device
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


@pytest.fixture
def tenant(db):
    return Tenant.objects.create(
        name="Negative Path Tenant",
        slug=f"negative-{uuid.uuid4().hex[:10]}",
        status=TenantStatus.ACTIVE,
    )


@pytest.fixture
def other_tenant(db):
    return Tenant.objects.create(
        name="Negative Other Tenant",
        slug=f"negative-other-{uuid.uuid4().hex[:10]}",
        status=TenantStatus.ACTIVE,
    )


@pytest.fixture
def platform_admin(db):
    actor = User.objects.create_user(
        email=f"negative-admin-{uuid.uuid4().hex[:8]}@example.test",
        password="Strong-password-123",
    )
    UserPlatformRole.objects.create(user=actor, role=PlatformRole.PLATFORM_ADMIN)
    return actor


@pytest.fixture
def tenant_admin(db, tenant):
    actor = User.objects.create_user(
        email=f"negative-tenant-admin-{uuid.uuid4().hex[:8]}@example.test",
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
        device_identifier=f"negative-device-{uuid.uuid4().hex[:8]}",
        device_type="environmental_sensor",
    )


@pytest.fixture
def admin_client(platform_admin):
    client = APIClient()
    client.force_login(platform_admin)
    return client


def make_ec_csr(device_id, *, common_name=None, san_uri=None, curve=None,
                hash_alg=None):
    curve = curve or ec.SECP256R1()
    hash_alg = hash_alg or hashes.SHA256()
    key = ec.generate_private_key(curve)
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
        .sign(key, hash_alg)
    )
    return key, request.public_bytes(serialization.Encoding.PEM)


def make_rsa_csr(device_id):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    request = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, str(device_id))]))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.UniformResourceIdentifier(f"urn:supa:device:{device_id}")]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    return key, request.public_bytes(serialization.Encoding.PEM)


def authorize(client, tenant, device, key) -> str:
    response = client.post(
        f"/api/v1/platform/tenants/{tenant.id}/devices/{device.id}/enrollment-authorizations/",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key,
    )
    assert response.status_code == 201, response.data
    return response.data["enrollment_token"]


def submit(client, token, csr_pem, key):
    return client.post(
        "/api/v1/device-enrollment/submissions/",
        {"enrollment_token": token, "csr_pem": csr_pem.decode("ascii")},
        format="json",
        HTTP_IDEMPOTENCY_KEY=key,
    )


def assert_no_credential_or_intent(tenant):
    assert not DeviceCredential.objects.filter(device__assignments__tenant=tenant).exists()
    assert not DeviceIssuanceIntent.objects.filter(tenant=tenant).exists()


# ---------------------------------------------------------------------------
# Token-level rejections
# ---------------------------------------------------------------------------


def test_wrong_token_is_rejected_without_intent(admin_client, tenant, registered_device):
    _key, csr_pem = make_ec_csr(registered_device.id)
    response = submit(APIClient(), "supa1.not-a-real-token", csr_pem, "wrong-token")
    assert response.status_code in (400, 403)
    assert_no_credential_or_intent(tenant)


def test_tampered_token_is_rejected_without_intent(admin_client, tenant, registered_device):
    token = authorize(admin_client, tenant, registered_device, "tamper-auth")
    replacement = "A" if token[8] != "A" else "B"
    tampered = token[:8] + replacement + token[9:]
    _key, csr_pem = make_ec_csr(registered_device.id)
    response = submit(APIClient(), tampered, csr_pem, "tamper-submit")
    assert response.status_code in (400, 403)
    assert_no_credential_or_intent(tenant)


def test_expired_token_is_rejected_without_intent(admin_client, tenant, registered_device):
    token = authorize(admin_client, tenant, registered_device, "expired-auth")
    DeviceEnrollmentAuthorization.objects.filter(tenant=tenant).update(
        expires_at=timezone.now() - timedelta(seconds=1)
    )
    _key, csr_pem = make_ec_csr(registered_device.id)
    response = submit(APIClient(), token, csr_pem, "expired-submit")
    assert response.status_code in (400, 403)
    assert_no_credential_or_intent(tenant)


def test_consumed_token_is_rejected_on_replay(admin_client, tenant, registered_device):
    token = authorize(admin_client, tenant, registered_device, "consumed-auth")
    _key, csr_pem = make_ec_csr(registered_device.id)
    first = submit(APIClient(), token, csr_pem, "consumed-submit")
    assert first.status_code == 202

    # Same token, new idempotency key: refused because the authorization is spent.
    replay = submit(APIClient(), token, csr_pem, "consumed-submit-2")
    assert replay.status_code in (400, 403)
    # Only the single legitimate intent exists and no credential is bound.
    assert DeviceIssuanceIntent.objects.filter(tenant=tenant).count() == 1
    assert not DeviceCredential.objects.filter(device=registered_device).exists()


def test_token_for_another_device_cannot_submit_csr_for_this_device(
    admin_client, tenant, registered_device
):
    token = authorize(admin_client, tenant, registered_device, "other-device-auth")
    # CSR is bound to a different immutable identity than the authorized device.
    _key, csr_pem = make_ec_csr(uuid.uuid4())
    response = submit(APIClient(), token, csr_pem, "other-device-submit")
    assert response.status_code in (400, 403)
    assert_no_credential_or_intent(tenant)


# ---------------------------------------------------------------------------
# CSR profile rejections
# ---------------------------------------------------------------------------


def test_csr_with_wrong_common_name_is_rejected(admin_client, tenant, registered_device):
    token = authorize(admin_client, tenant, registered_device, "cn-auth")
    other_id = uuid.uuid4()
    _key, csr_pem = make_ec_csr(registered_device.id, common_name=str(other_id))
    response = submit(APIClient(), token, csr_pem, "cn-submit")
    assert response.status_code in (400, 403)
    assert_no_credential_or_intent(tenant)


def test_csr_with_wrong_san_is_rejected(admin_client, tenant, registered_device):
    token = authorize(admin_client, tenant, registered_device, "san-auth")
    other_id = uuid.uuid4()
    _key, csr_pem = make_ec_csr(
        registered_device.id, san_uri=f"urn:supa:device:{other_id}"
    )
    response = submit(APIClient(), token, csr_pem, "san-submit")
    assert response.status_code in (400, 403)
    assert_no_credential_or_intent(tenant)


def test_csr_with_unsupported_signature_algorithm_is_rejected(
    admin_client, tenant, registered_device
):
    token = authorize(admin_client, tenant, registered_device, "rsa-auth")
    _key, csr_pem = make_rsa_csr(registered_device.id)
    response = submit(APIClient(), token, csr_pem, "rsa-submit")
    assert response.status_code in (400, 403)
    assert_no_credential_or_intent(tenant)


def test_csr_with_unsupported_key_type_is_rejected(admin_client, tenant, registered_device):
    token = authorize(admin_client, tenant, registered_device, "p384-auth")
    # ECDSA-SHA256 signature but a P-384 key: must fail the P-256 key-type rule.
    _key, csr_pem = make_ec_csr(registered_device.id, curve=ec.SECP384R1())
    response = submit(APIClient(), token, csr_pem, "p384-submit")
    assert response.status_code in (400, 403)
    assert_no_credential_or_intent(tenant)


# ---------------------------------------------------------------------------
# Idempotency-key conflict
# ---------------------------------------------------------------------------


def test_idempotency_key_conflict_across_authorizations_is_rejected(
    admin_client, tenant, registered_device
):
    token_a = authorize(admin_client, tenant, registered_device, "conflict-auth-a")
    token_b = authorize(admin_client, tenant, registered_device, "conflict-auth-b")
    _key_a, csr_a = make_ec_csr(registered_device.id)
    _key_b, csr_b = make_ec_csr(registered_device.id)

    first = submit(APIClient(), token_a, csr_a, "shared-idempotency-key")
    assert first.status_code == 202

    conflict = submit(APIClient(), token_b, csr_b, "shared-idempotency-key")
    assert conflict.status_code in (400, 409)
    assert DeviceIssuanceIntent.objects.filter(tenant=tenant).count() == 1
    assert not DeviceCredential.objects.filter(device=registered_device).exists()


# ---------------------------------------------------------------------------
# Cross-tenant and intent-scoping
# ---------------------------------------------------------------------------


def test_cross_tenant_authorization_is_not_found(
    admin_client, tenant, other_tenant, registered_device
):
    response = admin_client.post(
        f"/api/v1/platform/tenants/{other_tenant.id}/devices/{registered_device.id}/enrollment-authorizations/",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY="cross-tenant-auth",
    )
    assert response.status_code == 404
    assert no_enrollment_rows(other_tenant)


def no_enrollment_rows(tenant) -> bool:
    return not (
        DeviceEnrollmentAuthorization.objects.filter(tenant=tenant).exists()
        or DeviceIssuanceIntent.objects.filter(tenant=tenant).exists()
        or DeviceCredential.objects.filter(device__assignments__tenant=tenant).exists()
    )


def test_certificate_chain_with_wrong_intent_is_not_found(
    admin_client, tenant, registered_device
):
    token = authorize(admin_client, tenant, registered_device, "wrong-intent-auth")
    _key, csr_pem = make_ec_csr(registered_device.id)
    intent_id = submit(APIClient(), token, csr_pem, "wrong-intent-submit").data["intent_id"]

    # Correct token but an unrelated intent id: must not leak another intent.
    foreign = APIClient().post(
        f"/api/v1/device-enrollment/submissions/{uuid.uuid4()}/certificate-chain/",
        {"enrollment_token": token},
        format="json",
    )
    assert foreign.status_code == 404

    # Correct token and intent, but a second authorization's token: not bound.
    second_token = authorize(admin_client, tenant, registered_device, "wrong-intent-auth-2")
    mismatched = APIClient().post(
        f"/api/v1/device-enrollment/submissions/{intent_id}/certificate-chain/",
        {"enrollment_token": second_token},
        format="json",
    )
    assert mismatched.status_code == 404