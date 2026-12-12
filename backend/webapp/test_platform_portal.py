import pytest
from django.test import Client
from django.urls import reverse

from platform_core.devices.services import register_device
from platform_core.models import (
    AuditEvent,
    Device,
    DeviceAssignment,
    DeviceAssignmentStatus,
    DeviceEnrollmentAuthorization,
    Membership,
    MembershipStatus,
    PlatformRole,
    Tenant,
    TenantRole,
    TenantStatus,
    User,
    UserPlatformRole,
)
from platform_core.tenants.services import tenant_database_scope


@pytest.fixture
def platform_admin(db):
    user = User.objects.create_user(email="platform-ui@example.test", password="Strong-password-123")
    UserPlatformRole.objects.create(user=user, role=PlatformRole.PLATFORM_ADMIN)
    return user


@pytest.fixture
def tenant(db):
    return Tenant.objects.create(name="SUPA A3 Lab UI", slug="supa-a3-lab-ui", status=TenantStatus.ACTIVE)


@pytest.fixture
def tenant_admin(db, tenant):
    user = User.objects.create_user(email="tenant-admin-ui@example.test", password="Strong-password-123")
    Membership.objects.create(
        user=user, tenant=tenant, role=TenantRole.TENANT_ADMIN, status=MembershipStatus.ACTIVE
    )
    return user


def test_public_landing_page_is_served_without_login(client, db):
    response = client.get(reverse("home"))
    assert response.status_code == 200
    body = response.content.decode()
    assert "SUPA" in body
    assert reverse("webapp:login") in body


def test_platform_portal_requires_login(client, db):
    response = client.get(reverse("webapp:platform-console"))
    assert response.status_code == 302
    assert reverse("webapp:login") in response.url


def test_tenant_admin_cannot_access_platform_portal(client, tenant_admin):
    client.force_login(tenant_admin)
    response = client.get(reverse("webapp:platform-console"))
    assert response.status_code == 403


def test_platform_admin_overview_uses_registry_data(client, platform_admin, tenant):
    client.force_login(platform_admin)
    response = client.get(reverse("webapp:platform-console"))
    assert response.status_code == 200
    body = response.content.decode()
    assert tenant.name in body
    assert "Ringkasan platform" in body


def test_platform_admin_login_flow_redirects_to_portal(platform_admin):
    client = Client(enforce_csrf_checks=True)
    page = client.get(reverse("webapp:login"))
    assert page.status_code == 200
    token = client.cookies["csrftoken"].value
    response = client.post(
        reverse("webapp:login"),
        {
            "username": platform_admin.email,
            "password": "Strong-password-123",
            "csrfmiddlewaretoken": token,
        },
    )
    assert response.status_code == 302
    assert response.url == reverse("webapp:platform-console")


def test_invalid_login_returns_safe_error(client, platform_admin):
    # Existing account with a wrong password and an unknown account must yield the
    # same generic message (no account enumeration).
    existing = client.post(
        reverse("webapp:login"),
        {"username": platform_admin.email, "password": "wrong-password"},
    )
    unknown = client.post(
        reverse("webapp:login"),
        {"username": "ghost@example.test", "password": "wrong-password"},
    )
    assert existing.status_code == 200
    assert unknown.status_code == 200
    assert "tidak sesuai" in existing.content.decode()
    assert "tidak sesuai" in unknown.content.decode()


def test_tenant_create_and_approve_use_services(client, platform_admin):
    client.force_login(platform_admin)
    response = client.post(
        reverse("webapp:platform-tenant-new"), {"name": "UI Isolasi", "slug": "ui-isolasi"}
    )
    assert response.status_code == 302
    tenant = Tenant.objects.get(slug="ui-isolasi")
    assert tenant.status == TenantStatus.PENDING
    with tenant_database_scope(tenant.id):
        assert AuditEvent.objects.filter(action="tenant.created", tenant=tenant).exists()

    approve = client.post(reverse("webapp:platform-tenant-approve", args=[tenant.id]))
    assert approve.status_code == 302
    tenant.refresh_from_db()
    assert tenant.status == TenantStatus.ACTIVE


def test_tenant_create_requires_csrf(platform_admin):
    client = Client(enforce_csrf_checks=True)
    client.force_login(platform_admin)
    response = client.post(
        reverse("webapp:platform-tenant-new"), {"name": "No CSRF", "slug": "no-csrf"}
    )
    assert response.status_code == 403
    assert not Tenant.objects.filter(slug="no-csrf").exists()


def test_device_register_creates_active_assignment(client, platform_admin, tenant):
    client.force_login(platform_admin)
    response = client.post(
        reverse("webapp:platform-device-new"),
        {
            "tenant_id": str(tenant.id),
            "device_identifier": "UI-ESP32-01",
            "device_type": "esp32",
        },
    )
    assert response.status_code == 302
    with tenant_database_scope(tenant.id):
        device = Device.objects.get(device_identifier="UI-ESP32-01")
        assert device.lifecycle_status == "pending_registration"
        assert DeviceAssignment.objects.filter(
            device=device, tenant=tenant, status=DeviceAssignmentStatus.ACTIVE
        ).exists()
    detail = client.get(reverse("webapp:platform-device-detail", args=[device.id]))
    assert detail.status_code == 200
    assert "UI-ESP32-01" in detail.content.decode()


def test_device_lifecycle_transition_records_change(client, platform_admin, tenant):
    device = register_device(
        actor=platform_admin, tenant=tenant, device_identifier="UI-LIFE-01", device_type="esp32"
    )
    client.force_login(platform_admin)
    response = client.post(
        reverse("webapp:platform-device-lifecycle", args=[device.id]),
        {"tenant_id": str(tenant.id), "target_status": "suspended"},
    )
    assert response.status_code == 302
    with tenant_database_scope(tenant.id):
        device.refresh_from_db()
    assert device.lifecycle_status == "suspended"


def test_enrollment_authorization_token_is_shown_only_once(client, platform_admin, tenant):
    device = register_device(
        actor=platform_admin, tenant=tenant, device_identifier="UI-ENROLL-01", device_type="esp32"
    )
    client.force_login(platform_admin)
    response = client.post(
        reverse("webapp:platform-enrollment-create"),
        {"tenant_id": str(tenant.id), "device_id": str(device.id)},
    )
    assert response.status_code == 200
    assert response["Cache-Control"] == "no-store"
    body = response.content.decode()
    assert "supa1." in body
    with tenant_database_scope(tenant.id):
        assert DeviceEnrollmentAuthorization.objects.filter(device_id=device.id).exists()

    page = client.get(reverse("webapp:platform-enrollment"))
    assert page.status_code == 200
    assert "supa1." not in page.content.decode()


def test_audit_log_lists_sensitive_actions(client, platform_admin):
    client.force_login(platform_admin)
    client.post(reverse("webapp:platform-tenant-new"), {"name": "Audit Co", "slug": "audit-co"})
    response = client.get(reverse("webapp:platform-audit"))
    assert response.status_code == 200
    assert "tenant.created" in response.content.decode()


def test_platform_pages_do_not_break_on_empty_registry(client, platform_admin):
    client.force_login(platform_admin)
    for name in (
        "webapp:platform-tenants",
        "webapp:platform-devices",
        "webapp:platform-enrollment",
        "webapp:platform-credentials",
        "webapp:platform-audit",
    ):
        response = client.get(reverse(name))
        assert response.status_code == 200, name