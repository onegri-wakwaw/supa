import pytest
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.test import RequestFactory
from rest_framework.test import APIClient

from platform_core.middleware import TenantContextMiddleware
from platform_core.models import (
    EntitlementStatus, Membership, MembershipStatus, ModuleManifest, ModuleStatus,
    PlatformRole, Tenant, TenantRole, TenantStatus, User, UserPlatformRole,
)
from platform_core.services import mark_module_installed, set_module_entitlement


@pytest.fixture
def user(db):
    return User.objects.create_user(email="member@example.test", password="Strong-password-123")


@pytest.fixture
def tenant(db):
    return Tenant.objects.create(name="Tenant One", slug="tenant-one", status=TenantStatus.ACTIVE)


@pytest.fixture
def platform_admin(db):
    actor = User.objects.create_user(email="platform@example.test", password="Strong-password-123")
    UserPlatformRole.objects.create(user=actor, role=PlatformRole.PLATFORM_ADMIN)
    return actor


@pytest.mark.django_db
def test_user_can_have_memberships_in_multiple_tenants(user, tenant):
    second = Tenant.objects.create(name="Tenant Two", slug="tenant-two", status=TenantStatus.ACTIVE)
    Membership.objects.create(user=user, tenant=tenant, role=TenantRole.TENANT_ADMIN, status=MembershipStatus.ACTIVE)
    Membership.objects.create(user=user, tenant=second, role=TenantRole.MEMBER, status=MembershipStatus.ACTIVE)
    assert user.memberships.filter(status=MembershipStatus.ACTIVE).count() == 2


@pytest.mark.django_db
def test_tenant_selector_rejects_non_member(user, tenant):
    request = RequestFactory().get("/", HTTP_X_TENANT_SLUG=tenant.slug)
    request.user = user
    response = TenantContextMiddleware(lambda req: HttpResponse("ok"))(request)
    assert response.status_code == 403


@pytest.mark.django_db
def test_tenant_selector_accepts_active_member(user, tenant):
    Membership.objects.create(user=user, tenant=tenant, status=MembershipStatus.ACTIVE)
    request = RequestFactory().get("/", HTTP_X_TENANT_SLUG=tenant.slug)
    request.user = user
    response = TenantContextMiddleware(lambda req: HttpResponse(str(req.tenant.id)))(request)
    assert response.status_code == 200


@pytest.mark.django_db
def test_tenant_admin_cannot_grant_entitlement(user, tenant):
    module = ModuleManifest.objects.create(key="inventory", name="Inventory", version="1.0.0", status=ModuleStatus.INSTALLED)
    with pytest.raises(PermissionError):
        set_module_entitlement(tenant_id=tenant.id, module_key=module.key, enabled=True, actor=user)


@pytest.mark.django_db
def test_platform_admin_can_install_and_enable(platform_admin, tenant):
    module = ModuleManifest.objects.create(key="inventory", name="Inventory", version="1.0.0")
    mark_module_installed(module_key=module.key, actor=platform_admin)
    entitlement = set_module_entitlement(tenant_id=tenant.id, module_key=module.key, enabled=True, actor=platform_admin)
    assert ModuleManifest.objects.get(pk=module.pk).status == ModuleStatus.INSTALLED
    assert entitlement.status == EntitlementStatus.ENABLED


@pytest.mark.django_db
def test_uninstalled_module_cannot_be_enabled(platform_admin, tenant):
    ModuleManifest.objects.create(key="sales", name="Sales", version="1.0.0")
    with pytest.raises(ValidationError):
        set_module_entitlement(tenant_id=tenant.id, module_key="sales", enabled=True, actor=platform_admin)


@pytest.mark.django_db
def test_tenant_modules_api_requires_context(user):
    client = APIClient()
    client.force_authenticate(user)
    assert client.get("/api/v1/tenant/modules/").status_code == 403


@pytest.mark.django_db
def test_tenant_admin_cannot_access_platform_api(user):
    client = APIClient()
    client.force_authenticate(user)
    assert client.get("/api/v1/platform/tenants/").status_code == 403
