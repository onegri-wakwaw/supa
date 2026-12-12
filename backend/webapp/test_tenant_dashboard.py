import pytest
from django.urls import reverse

from platform_core.models import (
    AuditEvent, EntitlementStatus, Membership, MembershipStatus, ModuleManifest,
    ModuleStatus, Tenant, TenantModuleEntitlement, TenantRole, TenantStatus, User,
)
from platform_core.tenants.services import tenant_database_scope

PASSWORD = "Strong-password-123"


@pytest.mark.django_db
def test_dashboard_shows_tenant_scoped_metrics_and_audit(client):
    tenant = Tenant.objects.create(name="Dashboard Tenant", slug="dashboard-tenant", status=TenantStatus.ACTIVE)
    user = User.objects.create_user(email="dashboard@example.test", password=PASSWORD)
    with tenant_database_scope(tenant.id):
        Membership.objects.create(user=user, tenant=tenant, role=TenantRole.TENANT_ADMIN, status=MembershipStatus.ACTIVE)
        AuditEvent.objects.create(tenant=tenant, action="tenant.test", actor=user, resource_type="tenant")
    module = ModuleManifest.objects.create(key="inventory", name="Inventory", version="1.0", status=ModuleStatus.INSTALLED)
    with tenant_database_scope(tenant.id):
        TenantModuleEntitlement.objects.create(tenant=tenant, module=module, status=EntitlementStatus.ENABLED)
    client.force_login(user)
    session = client.session
    session["supa_tenant_slug"] = tenant.slug
    session.save()
    response = client.get(reverse("webapp:dashboard"))
    assert response.status_code == 200
    body = response.content.decode()
    assert "Kesiapan workspace" in body
    assert "tenant.test" in body
    assert "Inventory" in body


@pytest.mark.django_db
def test_dashboard_hides_other_tenant_audit(client):
    tenant = Tenant.objects.create(name="Visible", slug="visible-dashboard", status=TenantStatus.ACTIVE)
    other = Tenant.objects.create(name="Secret", slug="secret-dashboard", status=TenantStatus.ACTIVE)
    user = User.objects.create_user(email="member-dashboard@example.test", password=PASSWORD)
    with tenant_database_scope(tenant.id):
        Membership.objects.create(user=user, tenant=tenant, role=TenantRole.MEMBER, status=MembershipStatus.ACTIVE)
        AuditEvent.objects.create(tenant=tenant, action="visible.event")
    with tenant_database_scope(other.id):
        AuditEvent.objects.create(tenant=other, action="secret.event")
    client.force_login(user)
    session = client.session
    session["supa_tenant_slug"] = tenant.slug
    session.save()
    response = client.get(reverse("webapp:dashboard"))
    assert response.status_code == 200
    body = response.content.decode()
    assert "visible.event" in body
    assert "secret.event" not in body
