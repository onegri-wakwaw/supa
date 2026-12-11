import pytest
from django.urls import reverse

from platform_core.devices.services import register_device
from platform_core.models import (
    AuditEvent,
    EntitlementStatus,
    Membership,
    MembershipStatus,
    ModuleManifest,
    ModuleStatus,
    PlatformRole,
    Tenant,
    TenantModuleEntitlement,
    TenantRole,
    TenantStatus,
    User,
    UserPlatformRole,
)
from platform_core.tenants.services import tenant_database_scope

PASSWORD = "Strong-password-123"


@pytest.fixture
def user(db):
    return User.objects.create_user(
        email="dashboard-member@example.test", password=PASSWORD
    )


@pytest.fixture
def tenant(db):
    return Tenant.objects.create(
        name="Jamur Dashboard",
        slug="jamur-dashboard",
        status=TenantStatus.ACTIVE,
    )


@pytest.fixture
def active_member(user, tenant):
    with tenant_database_scope(tenant.id):
        return Membership.objects.create(
            user=user,
            tenant=tenant,
            role=TenantRole.TENANT_ADMIN,
            status=MembershipStatus.ACTIVE,
        )


def _login(client, user, tenant):
    client.force_login(user)
    session = client.session
    session["supa_tenant_slug"] = tenant.slug
    session.save()


def _create_module(tenant, *, key="inventory", name="Inventory"):
    module = ModuleManifest.objects.create(
        key=key,
        name=name,
        version="1.0",
        status=ModuleStatus.INSTALLED,
    )
    with tenant_database_scope(tenant.id):
        TenantModuleEntitlement.objects.create(
            tenant=tenant, module=module, status=EntitlementStatus.ENABLED
        )
    return module


def _create_audit_event(tenant, action, *, actor=None, resource_type=""):
    with tenant_database_scope(tenant.id):
        return AuditEvent.objects.create(
            tenant=tenant,
            action=action,
            actor=actor,
            resource_type=resource_type,
        )


@pytest.mark.django_db
def test_dashboard_metrics_are_derived_from_tenant_scoped_records(
    client, user, tenant, active_member
):
    second = User.objects.create_user(
        email="dashboard-second@example.test", password=PASSWORD
    )
    suspended = User.objects.create_user(
        email="dashboard-suspended@example.test", password=PASSWORD
    )
    with tenant_database_scope(tenant.id):
        Membership.objects.create(
            user=second,
            tenant=tenant,
            role=TenantRole.MEMBER,
            status=MembershipStatus.ACTIVE,
        )
        Membership.objects.create(
            user=suspended,
            tenant=tenant,
            role=TenantRole.MEMBER,
            status=MembershipStatus.SUSPENDED,
        )
    _create_module(tenant)
    register_device(
        actor=user,
        tenant=tenant,
        device_identifier="DASH-ESP32-01",
        device_type="esp32",
    )

    _login(client, user, tenant)
    response = client.get(reverse("webapp:dashboard"))

    assert response.status_code == 200
    metrics = {
        metric["label"]: metric["value"]
        for metric in response.context["dashboard_metrics"]
    }
    assert metrics == {
        "Modul aktif": 1,
        "Anggota aktif": 2,
        "Perangkat terhubung": 1,
        "Status workspace": "Active",
    }


@pytest.mark.django_db
def test_dashboard_does_not_count_another_tenants_modules_or_devices(
    client, user, tenant, active_member
):
    other_tenant = Tenant.objects.create(
        name="Tenant Lain", slug="tenant-lain", status=TenantStatus.ACTIVE
    )
    platform_admin = User.objects.create_user(
        email="dashboard-platform-actor@example.test", password=PASSWORD
    )
    UserPlatformRole.objects.create(
        user=platform_admin, role=PlatformRole.PLATFORM_ADMIN
    )
    _create_module(other_tenant, key="sales", name="Sales")
    register_device(
        actor=platform_admin,
        tenant=other_tenant,
        device_identifier="OTHER-ESP32-01",
        device_type="esp32",
    )

    _login(client, user, tenant)
    response = client.get(reverse("webapp:dashboard"))

    metrics = {
        metric["label"]: metric["value"]
        for metric in response.context["dashboard_metrics"]
    }
    assert metrics["Modul aktif"] == 0
    assert metrics["Perangkat terhubung"] == 0
    assert "Sales" not in response.content.decode()


@pytest.mark.django_db
def test_dashboard_activity_is_tenant_scoped(client, user, tenant, active_member):
    _create_audit_event(tenant, "device.registered", actor=user, resource_type="device")
    other_tenant = Tenant.objects.create(
        name="Tenant Rahasia", slug="tenant-rahasia", status=TenantStatus.ACTIVE
    )
    _create_audit_event(other_tenant, "tenant.secret", resource_type="tenant")

    _login(client, user, tenant)
    response = client.get(reverse("webapp:dashboard"))

    body = response.content.decode()
    assert "device.registered" in body
    assert "tenant.secret" not in body
    assert "Tenant Rahasia" not in body


@pytest.mark.django_db
def test_dashboard_activity_filter_matches_action_actor_or_resource(
    client, user, tenant, active_member
):
    _create_audit_event(tenant, "device.registered", actor=user, resource_type="device")
    _create_audit_event(tenant, "tenant.activated", resource_type="tenant")

    _login(client, user, tenant)
    response = client.get(reverse("webapp:dashboard"), {"q": "device"})

    body = response.content.decode()
    assert "device.registered" in body
    assert "tenant.activated" not in body


@pytest.mark.django_db
def test_dashboard_setup_checklist_tracks_workspace_readiness(
    client, user, tenant, active_member
):
    _login(client, user, tenant)
    response = client.get(reverse("webapp:dashboard"))

    body = response.content.decode()
    assert "KESESIAPAN WORKSPACE" in body
    assert "3 dari 4 langkah selesai" in body

    _create_module(tenant)
    response = client.get(reverse("webapp:dashboard"))
    assert "KESESIAPAN WORKSPACE" not in response.content.decode()


@pytest.mark.django_db
def test_dashboard_hides_setup_checklist_from_non_admin_members(client, tenant):
    member = User.objects.create_user(
        email="dashboard-plain-member@example.test", password=PASSWORD
    )
    with tenant_database_scope(tenant.id):
        Membership.objects.create(
            user=member,
            tenant=tenant,
            role=TenantRole.MEMBER,
            status=MembershipStatus.ACTIVE,
        )

    _login(client, member, tenant)
    response = client.get(reverse("webapp:dashboard"))

    assert response.status_code == 200
    assert "KESESIAPAN WORKSPACE" not in response.content.decode()


@pytest.mark.django_db
def test_platform_admin_can_view_selected_tenant_dashboard(client, db):
    admin = User.objects.create_user(
        email="dashboard-platform@example.test", password=PASSWORD
    )
    UserPlatformRole.objects.create(user=admin, role=PlatformRole.PLATFORM_ADMIN)
    tenant = Tenant.objects.create(
        name="Dashboard Platform", slug="dashboard-platform", status=TenantStatus.ACTIVE
    )

    _login(client, admin, tenant)
    response = client.get(reverse("webapp:dashboard"))

    body = response.content.decode()
    assert response.status_code == 200
    assert "Administrator platform" in body
    assert "KESESIAPAN WORKSPACE" in body
