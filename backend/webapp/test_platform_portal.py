import pytest
from django.urls import reverse

from platform_core.models import (
    AuditEvent, Membership, MembershipStatus, PlatformRole, Tenant, TenantRole,
    TenantStatus, User, UserPlatformRole,
)
from platform_core.tenants.services import tenant_database_scope

PASSWORD = "Strong-password-123"


@pytest.fixture
def platform_admin(db):
    user = User.objects.create_user(email="platform-portal@example.test", password=PASSWORD)
    UserPlatformRole.objects.create(user=user, role=PlatformRole.PLATFORM_ADMIN)
    return user


@pytest.fixture
def tenant(db):
    return Tenant.objects.create(name="Portal Tenant", slug="portal-tenant", status=TenantStatus.ACTIVE)


@pytest.mark.django_db
def test_public_landing_page_is_available(client):
    response = client.get(reverse("home"))
    assert response.status_code == 200
    assert "SUPA" in response.content.decode()


@pytest.mark.django_db
def test_platform_portal_requires_platform_admin(client, tenant):
    user = User.objects.create_user(email="ordinary@example.test", password=PASSWORD)
    client.force_login(user)
    assert client.get(reverse("webapp:platform-console")).status_code == 403


@pytest.mark.django_db
def test_platform_admin_can_view_tenant_registry(client, platform_admin, tenant):
    client.force_login(platform_admin)
    response = client.get(reverse("webapp:platform-console"))
    assert response.status_code == 200
    assert tenant.name in response.content.decode()


@pytest.mark.django_db
def test_platform_admin_can_create_pending_tenant_with_audit(client, platform_admin):
    client.force_login(platform_admin)
    response = client.post(reverse("webapp:platform-tenant-new"), {
        "name": "Tenant Baru", "slug": "tenant-baru",
    })
    assert response.status_code == 302
    created = Tenant.objects.get(slug="tenant-baru")
    assert created.status == TenantStatus.PENDING
    with tenant_database_scope(created.id):
        assert AuditEvent.objects.filter(tenant=created, action="tenant.created").exists()


@pytest.mark.django_db
def test_tenant_approval_and_lifecycle_are_audited(client, platform_admin):
    created = Tenant.objects.create(name="Pending", slug="pending-portal", status=TenantStatus.PENDING)
    client.force_login(platform_admin)
    response = client.post(reverse("webapp:platform-tenant-approve", args=[created.id]))
    assert response.status_code == 302
    created.refresh_from_db()
    assert created.status == TenantStatus.ACTIVE
    with tenant_database_scope(created.id):
        assert AuditEvent.objects.filter(tenant=created, action="tenant.activated").exists()
    response = client.post(reverse("webapp:platform-tenant-transition", args=[created.id]), {"target": "suspended"})
    assert response.status_code == 302
    created.refresh_from_db()
    assert created.status == TenantStatus.SUSPENDED


@pytest.mark.django_db
def test_platform_admin_login_redirects_to_platform_console(client, platform_admin):
    response = client.post(reverse("webapp:login"), {
        "username": platform_admin.email, "password": PASSWORD,
    })
    assert response.status_code == 302
    assert response.url == reverse("webapp:platform-console")
