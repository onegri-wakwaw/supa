from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone
from rest_framework.test import APIClient

from platform_core.devices.credentials import (
    activate_device_credential,
    attach_device_credential,
    resolve_mtls_device_principal,
    revoke_device_credential,
)
from platform_core.devices.mqtt_acl import (
    render_mqtt_device_acl,
    render_mqtt_device_certificate_bindings,
)
from platform_core.devices.models import (
    DeviceAssignment,
    DeviceAssignmentStatus,
    DeviceCapability,
    DeviceConnectionState,
    DeviceCredential,
    DeviceCredentialStatus,
    DeviceLifecycleStatus,
    DeviceStatus,
)
from platform_core.devices.services import (
    register_device,
    reassign_device,
    release_device_assignment,
    transition_device_lifecycle,
    update_device_status,
    upsert_device_capability,
)
from platform_core.models import (
    AuditEvent,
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
def device_admin(db):
    return User.objects.create_user(email="device-admin@example.test", password="Strong-password-123")


@pytest.fixture
def tenant(db):
    return Tenant.objects.create(name="Device Tenant", slug="device-tenant", status=TenantStatus.ACTIVE)


@pytest.fixture
def tenant_admin(device_admin, tenant):
    Membership.objects.create(
        user=device_admin,
        tenant=tenant,
        role=TenantRole.TENANT_ADMIN,
        status=MembershipStatus.ACTIVE,
    )
    return device_admin


@pytest.fixture
def platform_admin(db):
    actor = User.objects.create_user(email="device-platform@example.test", password="Strong-password-123")
    UserPlatformRole.objects.create(user=actor, role=PlatformRole.PLATFORM_ADMIN)
    return actor


@pytest.fixture
def registered_device(tenant_admin, tenant):
    return register_device(
        actor=tenant_admin,
        tenant=tenant,
        device_identifier="sensor-site-001",
        device_type="environmental_sensor",
        manufacturer="SUPA",
        model="S1",
    )


class AcceptCertificate:
    def verify_device_certificate(self, *, certificate_metadata):
        return bool(certificate_metadata["certificate_fingerprint"])


@pytest.mark.django_db
def test_device_registration_is_idempotent_and_rejects_unknown_fields(tenant_admin, tenant):
    client = APIClient()
    client.force_login(tenant_admin)
    headers = {"HTTP_X_TENANT_SLUG": tenant.slug, "HTTP_IDEMPOTENCY_KEY": "register-device-001"}
    payload = {"device_identifier": "api-sensor-001", "device_type": "temperature_sensor"}

    first = client.post("/api/v1/devices/", payload, format="json", **headers)
    replay = client.post("/api/v1/devices/", payload, format="json", **headers)
    assert first.status_code == 201
    assert replay.status_code == 201
    assert first.data["id"] == replay.data["id"]
    assert first.data["lifecycle_status"] == DeviceLifecycleStatus.PENDING_REGISTRATION

    missing_key = client.post(
        "/api/v1/devices/",
        {"device_identifier": "api-sensor-002", "device_type": "temperature_sensor"},
        format="json",
        HTTP_X_TENANT_SLUG=tenant.slug,
    )
    assert missing_key.status_code == 400

    unknown = client.post(
        "/api/v1/devices/",
        {"device_identifier": "api-sensor-003", "device_type": "temperature_sensor", "tenant_id": str(tenant.id)},
        format="json",
        **headers,
    )
    assert unknown.status_code == 400


@pytest.mark.django_db
def test_cross_tenant_device_access_is_not_found(tenant_admin, tenant, registered_device):
    other_tenant = Tenant.objects.create(name="Other Device Tenant", slug="other-device-tenant", status=TenantStatus.ACTIVE)
    Membership.objects.create(
        user=tenant_admin,
        tenant=other_tenant,
        role=TenantRole.TENANT_ADMIN,
        status=MembershipStatus.ACTIVE,
    )
    client = APIClient()
    client.force_login(tenant_admin)
    response = client.get(
        f"/api/v1/devices/{registered_device.id}/",
        HTTP_X_TENANT_SLUG=other_tenant.slug,
    )
    assert response.status_code == 404
    assert not DeviceAssignment.objects.filter(device=registered_device, tenant=other_tenant).exists()


@pytest.mark.django_db
def test_member_without_tenant_admin_role_cannot_manage_devices(db, tenant):
    user = User.objects.create_user(email="device-member@example.test", password="Strong-password-123")
    Membership.objects.create(
        user=user,
        tenant=tenant,
        role=TenantRole.MEMBER,
        status=MembershipStatus.ACTIVE,
    )
    client = APIClient()
    client.force_login(user)
    response = client.get("/api/v1/devices/", HTTP_X_TENANT_SLUG=tenant.slug)
    assert response.status_code == 403


@pytest.mark.django_db
def test_lifecycle_requires_valid_certificate_and_revocation_blocks_authentication(
    tenant_admin, tenant, registered_device
):
    transition_device_lifecycle(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        target_status=DeviceLifecycleStatus.PROVISIONING,
    )
    with pytest.raises(ValidationError, match="valid, verified mTLS"):
        transition_device_lifecycle(
            actor=tenant_admin,
            tenant=tenant,
            device_id=registered_device.id,
            target_status=DeviceLifecycleStatus.ACTIVE,
        )

    now = timezone.now()
    credential = attach_device_credential(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        certificate_serial_number="serial-001",
        certificate_fingerprint="a" * 64,
        issuer_reference="ca://supa/test",
        valid_from=now - timedelta(minutes=1),
        expires_at=now + timedelta(days=30),
    )
    assert credential.status == DeviceCredentialStatus.PENDING
    activated = activate_device_credential(
        credential_id=credential.id,
        tenant=tenant,
        verifier=AcceptCertificate(),
        actor=tenant_admin,
    )
    assert activated.status == DeviceCredentialStatus.ACTIVE

    active_device = transition_device_lifecycle(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        target_status=DeviceLifecycleStatus.ACTIVE,
    )
    assert active_device.lifecycle_status == DeviceLifecycleStatus.ACTIVE
    principal = resolve_mtls_device_principal(
        certificate_fingerprint="a" * 64,
        requested_tenant_id=tenant.id,
    )
    assert principal.device_id == str(registered_device.id)
    assert principal.tenant_id == str(tenant.id)

    revoked = revoke_device_credential(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        credential_id=credential.id,
    )
    assert revoked.status == DeviceCredentialStatus.REVOKED
    assert revoked.revoked_at is not None
    assert registered_device.credentials.count() == 1
    with pytest.raises(PermissionDenied, match="not active and valid"):
        resolve_mtls_device_principal(
            certificate_fingerprint="a" * 64,
            requested_tenant_id=tenant.id,
        )
    registered_device.refresh_from_db()
    assert registered_device.lifecycle_status == DeviceLifecycleStatus.SUSPENDED
    assert registered_device.assignments.get().status == DeviceAssignmentStatus.ACTIVE


@pytest.mark.django_db
def test_registry_mqtt_acl_grants_only_currently_eligible_device_identity(
    tenant_admin, tenant, registered_device
):
    now = timezone.now()
    pending = attach_device_credential(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        certificate_serial_number="serial-acl-pending",
        certificate_fingerprint="f" * 64,
        issuer_reference="ca://supa/acl-test",
        valid_from=now - timedelta(minutes=1),
        expires_at=now + timedelta(days=30),
    )
    assert pending.status == DeviceCredentialStatus.PENDING
    assert render_mqtt_device_acl(tenant=tenant) == ""

    activate_device_credential(credential_id=pending.id, tenant=tenant, verifier=AcceptCertificate())
    transition_device_lifecycle(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        target_status=DeviceLifecycleStatus.PROVISIONING,
    )
    transition_device_lifecycle(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        target_status=DeviceLifecycleStatus.ACTIVE,
    )

    acl = render_mqtt_device_acl(tenant=tenant)
    topic_root = f"platform/{tenant.id}/devices/{registered_device.id}"
    assert f"user {registered_device.id}" in acl
    assert f"topic write {topic_root}/telemetry" in acl
    assert f"topic read {topic_root}/command" in acl
    assert f"topic write {topic_root}/command_ack" in acl
    assert "platform/+/" not in acl
    assert acl.count("user ") == 1
    other_tenant = Tenant.objects.create(
        name="Other MQTT Tenant", slug="other-mqtt-tenant", status=TenantStatus.ACTIVE
    )
    assert render_mqtt_device_acl(tenant=other_tenant) == ""

    # The registry remains authoritative: assignment-preserving suspension also
    # removes the device's broker grant from the next deterministic render.
    transition_device_lifecycle(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        target_status=DeviceLifecycleStatus.SUSPENDED,
    )
    assert render_mqtt_device_acl(tenant=tenant) == ""

    transition_device_lifecycle(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        target_status=DeviceLifecycleStatus.ACTIVE,
    )
    release_device_assignment(
        actor=tenant_admin, tenant=tenant, device_id=registered_device.id
    )
    assert render_mqtt_device_acl(tenant=tenant) == ""


def test_registry_certificate_binding_map_tracks_only_active_credentials(
    tenant_admin, tenant, registered_device
):
    now = timezone.now()
    fingerprint = "c" * 64
    credential = attach_device_credential(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        certificate_serial_number="serial-binding",
        certificate_fingerprint=fingerprint,
        issuer_reference="ca://supa/binding-test",
        valid_from=now - timedelta(minutes=1),
        expires_at=now + timedelta(days=1),
    )
    assert render_mqtt_device_certificate_bindings(tenant=tenant) == ""

    activate_device_credential(credential_id=credential.id, tenant=tenant, verifier=AcceptCertificate())
    transition_device_lifecycle(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        target_status=DeviceLifecycleStatus.PROVISIONING,
    )
    transition_device_lifecycle(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        target_status=DeviceLifecycleStatus.ACTIVE,
    )

    expected = f"{fingerprint} {registered_device.id}"
    assert render_mqtt_device_certificate_bindings(tenant=tenant) == expected
    assert render_mqtt_device_certificate_bindings(
        tenant=tenant, now=now + timedelta(days=2)
    ) == ""
    other_tenant = Tenant.objects.create(
        name="Other Binding Tenant", slug="other-binding-tenant", status=TenantStatus.ACTIVE
    )
    assert render_mqtt_device_certificate_bindings(tenant=other_tenant) == ""

    revoke_device_credential(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        credential_id=credential.id,
    )
    assert render_mqtt_device_certificate_bindings(tenant=tenant) == ""


def test_registry_mqtt_acl_rejects_expired_credentials_and_suspended_tenants(
    tenant_admin, tenant, registered_device
):
    now = timezone.now()
    credential = attach_device_credential(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        certificate_serial_number="serial-acl-expiring",
        certificate_fingerprint="9" * 64,
        issuer_reference="ca://supa/acl-expiring",
        valid_from=now - timedelta(minutes=1),
        expires_at=now + timedelta(days=1),
    )
    activate_device_credential(credential_id=credential.id, tenant=tenant, verifier=AcceptCertificate())
    transition_device_lifecycle(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        target_status=DeviceLifecycleStatus.PROVISIONING,
    )
    transition_device_lifecycle(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        target_status=DeviceLifecycleStatus.ACTIVE,
    )

    assert render_mqtt_device_acl(tenant=tenant, now=now + timedelta(days=2)) == ""
    tenant.status = TenantStatus.SUSPENDED
    tenant.save(update_fields=("status", "updated_at"))
    assert render_mqtt_device_acl(tenant=tenant) == ""


def test_certificate_rotation_preserves_history_and_old_certificate_can_be_revoked(
    tenant_admin, tenant, registered_device
):
    now = timezone.now()
    old = attach_device_credential(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        certificate_serial_number="serial-old",
        certificate_fingerprint="b" * 64,
        issuer_reference="ca://supa/test",
        valid_from=now - timedelta(minutes=1),
        expires_at=now + timedelta(days=10),
    )
    activate_device_credential(credential_id=old.id, tenant=tenant, verifier=AcceptCertificate())
    transition_device_lifecycle(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        target_status=DeviceLifecycleStatus.PROVISIONING,
    )
    transition_device_lifecycle(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        target_status=DeviceLifecycleStatus.ACTIVE,
    )

    new = attach_device_credential(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        certificate_serial_number="serial-new",
        certificate_fingerprint="c" * 64,
        issuer_reference="ca://supa/test",
        valid_from=now - timedelta(minutes=1),
        expires_at=now + timedelta(days=20),
    )
    activate_device_credential(credential_id=new.id, tenant=tenant, verifier=AcceptCertificate())
    revoke_device_credential(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        credential_id=old.id,
    )

    assert DeviceCredential.objects.filter(device=registered_device).count() == 2
    assert DeviceCredential.objects.get(pk=old.pk).status == DeviceCredentialStatus.REVOKED
    assert DeviceCredential.objects.get(pk=new.pk).status == DeviceCredentialStatus.ACTIVE
    assert resolve_mtls_device_principal(
        certificate_fingerprint="c" * 64,
        requested_tenant_id=tenant.id,
    ).device_id == str(registered_device.id)
    with pytest.raises(PermissionDenied):
        resolve_mtls_device_principal(certificate_fingerprint="b" * 64, requested_tenant_id=tenant.id)


@pytest.mark.django_db
def test_expired_credential_cannot_be_activated_or_authenticated(tenant_admin, tenant, registered_device):
    now = timezone.now()
    expired = attach_device_credential(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        certificate_serial_number="serial-expired",
        certificate_fingerprint="d" * 64,
        issuer_reference="ca://supa/expired",
        valid_from=now - timedelta(days=2),
        expires_at=now - timedelta(days=1),
    )
    with pytest.raises(ValidationError, match="currently valid"):
        activate_device_credential(
            credential_id=expired.id,
            tenant=tenant,
            verifier=AcceptCertificate(),
        )
    with pytest.raises(PermissionDenied):
        resolve_mtls_device_principal(
            certificate_fingerprint="d" * 64,
            requested_tenant_id=tenant.id,
        )
    assert DeviceCredential.objects.get(pk=expired.pk).status == DeviceCredentialStatus.PENDING


@pytest.mark.django_db
def test_device_metadata_rejects_private_key_material(tenant_admin, tenant):
    with pytest.raises(ValidationError, match="Private key material"):
        register_device(
            actor=tenant_admin,
            tenant=tenant,
            device_identifier="private-key-device",
            device_type="controller",
            metadata={"nested": {"private_key_secret": "should-not-be-stored"}},
        )
    with pytest.raises(ValidationError, match="Private key material"):
        attach_device_credential(
            actor=tenant_admin,
            tenant=tenant,
            device_id=register_device(
                actor=tenant_admin,
                tenant=tenant,
                device_identifier="credential-key-device",
                device_type="controller",
            ).id,
            certificate_serial_number="serial-private",
            certificate_fingerprint="e" * 64,
            issuer_reference="-----BEGIN PRIVATE KEY-----secret",
            valid_from=timezone.now() - timedelta(minutes=1),
            expires_at=timezone.now() + timedelta(days=1),
        )


@pytest.mark.django_db
def test_capability_and_status_are_current_snapshots_without_event_history(
    tenant_admin, tenant, registered_device
):
    first = upsert_device_capability(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        capability_code="temperature.read",
        capability_version="1.0",
        configuration={"unit": "celsius"},
    )
    updated = upsert_device_capability(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        capability_code="temperature.read",
        capability_version="2.0",
        configuration={"unit": "kelvin"},
    )
    assert first.pk == updated.pk
    assert DeviceCapability.objects.filter(device=registered_device).count() == 1
    assert updated.capability_version == "2.0"

    now = timezone.now()
    first_status = update_device_status(
        tenant=tenant,
        device_id=registered_device.id,
        connection_state=DeviceConnectionState.CONNECTED,
        last_seen_at=now,
        last_heartbeat_at=now,
        firmware_version="1.2.3",
        health_metadata={"battery_percent": 87},
    )
    second_status = update_device_status(
        tenant=tenant,
        device_id=registered_device.id,
        connection_state=DeviceConnectionState.DISCONNECTED,
        last_seen_at=now + timedelta(minutes=1),
    )
    assert first_status.pk == second_status.pk
    assert DeviceStatus.objects.filter(device=registered_device).count() == 1
    assert second_status.connection_state == DeviceConnectionState.DISCONNECTED
    assert second_status.last_seen_at == now + timedelta(minutes=1)
    assert second_status.last_heartbeat_at == now
    with pytest.raises(ValidationError, match="stale status update"):
        update_device_status(
            tenant=tenant,
            device_id=registered_device.id,
            connection_state=DeviceConnectionState.CONNECTED,
            last_seen_at=now,
        )


@pytest.mark.django_db
def test_assignment_release_and_platform_reassignment_require_fresh_credentials(
    tenant_admin, tenant, platform_admin, registered_device
):
    destination = Tenant.objects.create(
        name="Destination Device Tenant", slug="destination-device-tenant", status=TenantStatus.ACTIVE
    )
    now = timezone.now()
    transition_device_lifecycle(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        target_status=DeviceLifecycleStatus.PROVISIONING,
    )
    old_credential = attach_device_credential(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        certificate_serial_number="source-tenant-serial",
        certificate_fingerprint="f" * 64,
        issuer_reference="ca://supa/source",
        valid_from=now - timedelta(minutes=1),
        expires_at=now + timedelta(days=30),
    )
    activate_device_credential(
        credential_id=old_credential.id,
        tenant=tenant,
        verifier=AcceptCertificate(),
        actor=tenant_admin,
    )
    transition_device_lifecycle(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
        target_status=DeviceLifecycleStatus.ACTIVE,
    )

    released = release_device_assignment(
        actor=tenant_admin,
        tenant=tenant,
        device_id=registered_device.id,
    )
    old_credential.refresh_from_db()
    registered_device.refresh_from_db()
    assert released.status == DeviceAssignmentStatus.RELEASED
    assert old_credential.status == DeviceCredentialStatus.REVOKED
    assert old_credential.revoked_at is not None
    assert registered_device.lifecycle_status == DeviceLifecycleStatus.PROVISIONING
    assert AuditEvent.objects.filter(
        action="device.credential.revoked",
        tenant=tenant,
        resource_id=str(old_credential.id),
    ).exists()
    with pytest.raises(PermissionDenied):
        resolve_mtls_device_principal(
            certificate_fingerprint="f" * 64,
            requested_tenant_id=tenant.id,
        )

    moved = reassign_device(
        actor=platform_admin,
        device_id=registered_device.id,
        previous_tenant_id=tenant.id,
        new_tenant_id=destination.id,
    )
    assert moved.status == DeviceAssignmentStatus.ACTIVE
    assert moved.tenant_id == destination.id
    assert DeviceAssignment.objects.filter(device=registered_device).count() == 2
    with pytest.raises(PermissionDenied):
        resolve_mtls_device_principal(
            certificate_fingerprint="f" * 64,
            requested_tenant_id=destination.id,
        )
    with pytest.raises(ValidationError, match="valid, verified mTLS"):
        transition_device_lifecycle(
            actor=platform_admin,
            tenant=destination,
            device_id=registered_device.id,
            target_status=DeviceLifecycleStatus.ACTIVE,
        )

    new_credential = attach_device_credential(
        actor=platform_admin,
        tenant=destination,
        device_id=registered_device.id,
        certificate_serial_number="destination-tenant-serial",
        certificate_fingerprint="1" * 64,
        issuer_reference="ca://supa/destination",
        valid_from=now - timedelta(minutes=1),
        expires_at=now + timedelta(days=30),
    )
    activate_device_credential(
        credential_id=new_credential.id,
        tenant=destination,
        verifier=AcceptCertificate(),
        actor=platform_admin,
    )
    transition_device_lifecycle(
        actor=platform_admin,
        tenant=destination,
        device_id=registered_device.id,
        target_status=DeviceLifecycleStatus.ACTIVE,
    )
    assert resolve_mtls_device_principal(
        certificate_fingerprint="1" * 64,
        requested_tenant_id=destination.id,
    ).tenant_id == str(destination.id)
    with pytest.raises(PermissionDenied):
        resolve_mtls_device_principal(
            certificate_fingerprint="f" * 64,
            requested_tenant_id=destination.id,
        )

    history = APIClient()
    history.force_login(tenant_admin)
    response = history.get(
        f"/api/v1/devices/{registered_device.id}/assignments/",
        HTTP_X_TENANT_SLUG=tenant.slug,
    )
    assert response.status_code == 200
    assert response.data["count"] == 1
    assert response.data["results"][0]["status"] == DeviceAssignmentStatus.RELEASED


@pytest.mark.django_db
def test_device_identifier_is_permanent_and_globally_unique(tenant_admin, tenant, platform_admin):
    first = register_device(
        actor=tenant_admin,
        tenant=tenant,
        device_identifier="global-identifier-001",
        device_type="gateway",
    )
    second_tenant = Tenant.objects.create(
        name="Second Device Tenant", slug="second-device-tenant", status=TenantStatus.ACTIVE
    )
    with pytest.raises(ValidationError, match="already registered|conflicts"):
        register_device(
            actor=platform_admin,
            tenant=second_tenant,
            device_identifier="global-identifier-001",
            device_type="gateway",
        )

    first.device_identifier = "changed-identifier"
    with pytest.raises(ValidationError, match="immutable"):
        first.save(update_fields=("device_identifier",))


@pytest.mark.django_db
def test_platform_admin_registry_overview_uses_tenant_scopes(platform_admin, tenant):
    destination = Tenant.objects.create(
        name="Registry Destination", slug="registry-destination", status=TenantStatus.ACTIVE
    )
    first = register_device(
        actor=platform_admin,
        tenant=tenant,
        device_identifier="platform-registry-a",
        device_type="gateway",
    )
    register_device(
        actor=platform_admin,
        tenant=destination,
        device_identifier="platform-registry-b",
        device_type="gateway",
    )
    release_device_assignment(actor=platform_admin, tenant=tenant, device_id=first.id)
    client = APIClient()
    client.force_login(platform_admin)
    response = client.get("/api/v1/platform/devices/")
    assert response.status_code == 200
    assert {item["device_identifier"] for item in response.data["results"]} == {
        "platform-registry-a",
        "platform-registry-b",
    }
    registry_items = {item["device_identifier"]: item for item in response.data["results"]}
    assert registry_items["platform-registry-a"]["tenant_id"] is None
    assert registry_items["platform-registry-a"]["assignment_status"] == DeviceAssignmentStatus.RELEASED
    assert registry_items["platform-registry-b"]["tenant_id"] == str(destination.id)


@pytest.mark.django_db
def test_device_api_fails_closed_without_tenant_context(tenant_admin):
    client = APIClient()
    client.force_login(tenant_admin)
    response = client.get("/api/v1/devices/")
    assert response.status_code == 403


@pytest.mark.django_db
def test_device_api_distinguishes_hardware_registry_from_push_tokens(tenant_admin, tenant):
    client = APIClient()
    client.force_login(tenant_admin)
    response = client.post(
        "/api/v1/devices/",
        {"device_identifier": "hardware-001", "device_type": "gateway"},
        format="json",
        HTTP_X_TENANT_SLUG=tenant.slug,
        HTTP_IDEMPOTENCY_KEY="hardware-create-001",
    )
    assert response.status_code == 201
    assert response.data["device_identifier"] == "hardware-001"


@pytest.mark.django_db
def test_device_registry_routes_are_documented_in_openapi():
    schema = APIClient().get("/api/schema/")
    assert schema.status_code == 200
    paths = schema.data["paths"]
    assert "/api/v1/devices/" in paths
    assert "/api/v1/devices/{device_id}/credentials/" in paths
    assert "/api/v1/platform/devices/" in paths
    assert "/api/v1/device-enrollment/submissions/" in paths
    assert "/api/v1/platform/tenants/{tenant_id}/devices/{device_id}/enrollment-authorizations/" in paths
    assert "/api/v1/platform/tenants/{tenant_id}/device-issuance-intents/{intent_id}/" in paths
    registration = paths["/api/v1/devices/"]["post"]
    assert any(
        parameter["in"] == "header"
        and parameter["name"] == "Idempotency-Key"
        and parameter["required"]
        for parameter in registration["parameters"]
    )
    credential_schema = schema.data["components"]["schemas"]["DeviceCredential"]
    assert "external_credential_reference" not in credential_schema["properties"]
