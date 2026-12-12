import pytest
from django.urls import reverse

from types import SimpleNamespace

from django.http import HttpResponse

from webapp.decorators import require_tenant_module
from platform_core.models import (
    EntitlementStatus,
    Membership,
    MembershipStatus,
    ModuleManifest,
    ModuleStatus,
    Tenant,
    TenantRole,
    TenantStatus,
    TenantModuleEntitlement,
    User,
    UserPlatformRole,
    PlatformRole,
)


@pytest.fixture
def user(db):
    return User.objects.create_user(email="web-member@example.test", password="Strong-password-123")


@pytest.fixture
def tenant(db):
    return Tenant.objects.create(name="Jamur Sejahtera", slug="jamur-sejahtera", status=TenantStatus.ACTIVE)


@pytest.fixture
def active_member(user, tenant):
    return Membership.objects.create(
        user=user, tenant=tenant, role=TenantRole.TENANT_ADMIN, status=MembershipStatus.ACTIVE
    )


@pytest.mark.django_db
def test_dashboard_requires_login(client):
    response = client.get(reverse("webapp:dashboard"))
    assert response.status_code == 302
    assert reverse("webapp:login") in response.url


@pytest.mark.django_db
def test_login_and_dashboard_for_selected_tenant(client, user, tenant, active_member):
    assert client.login(email=user.email, password="Strong-password-123")
    session = client.session
    session["supa_tenant_slug"] = tenant.slug
    session.save()

    response = client.get(reverse("webapp:dashboard"))
    assert response.status_code == 200
    assert "Jamur Sejahtera" in response.content.decode()


@pytest.mark.django_db
def test_tenant_switch_lists_only_active_memberships(client, user, tenant, active_member):
    second = Tenant.objects.create(name="Tenant Kedua", slug="tenant-kedua", status=TenantStatus.ACTIVE)
    Membership.objects.create(user=user, tenant=second, status=MembershipStatus.SUSPENDED)
    client.force_login(user)

    response = client.get(reverse("webapp:switch-tenant"))
    assert response.status_code == 200
    body = response.content.decode()
    assert tenant.name in body
    assert second.name not in body


@pytest.mark.django_db
def test_tenant_switch_persists_only_authorized_tenant(client, user, tenant, active_member):
    client.force_login(user)
    response = client.post(reverse("webapp:switch-tenant"), {"tenant": tenant.slug})
    assert response.status_code == 302
    assert client.session["supa_tenant_slug"] == tenant.slug

    other = Tenant.objects.create(name="Tenant Asing", slug="tenant-asing", status=TenantStatus.ACTIVE)
    denied = client.post(reverse("webapp:switch-tenant"), {"tenant": other.slug})
    assert denied.status_code == 200
    assert client.session["supa_tenant_slug"] == tenant.slug


@pytest.mark.django_db
def test_switching_to_disabled_or_unknown_tenant_is_denied(client, user):
    client.force_login(user)
    disabled = Tenant.objects.create(name="Nonaktif", slug="nonaktif", status=TenantStatus.SUSPENDED)
    response = client.post(reverse("webapp:switch-tenant"), {"tenant": disabled.slug})
    assert response.status_code == 200
    assert "supa_tenant_slug" not in client.session


@pytest.mark.django_db
def test_enabled_module_is_shown_and_disabled_module_is_not(client, user, tenant, active_member):
    enabled = ModuleManifest.objects.create(
        key="inventory", name="Inventory", version="1.0", status=ModuleStatus.INSTALLED,
        manifest={"navigation": [{"label": "Persediaan", "url_name": "webapp:tenant-settings", "roles": ["tenant_admin"]}]},
    )
    disabled = ModuleManifest.objects.create(
        key="sales", name="Sales", version="1.0", status=ModuleStatus.INSTALLED
    )
    TenantModuleEntitlement.objects.create(
        tenant=tenant, module=enabled, status=EntitlementStatus.ENABLED
    )
    TenantModuleEntitlement.objects.create(
        tenant=tenant, module=disabled, status=EntitlementStatus.DISABLED
    )
    client.force_login(user)
    session = client.session
    session["supa_tenant_slug"] = tenant.slug
    session.save()

    response = client.get(reverse("webapp:dashboard"))
    body = response.content.decode()
    assert "Persediaan" in body
    assert "Sales" not in body


@pytest.mark.django_db
def test_tenant_admin_cannot_open_platform_console(client, user, tenant, active_member):
    client.force_login(user)
    response = client.get(reverse("webapp:platform-console"))
    assert response.status_code == 403


@pytest.mark.django_db
def test_platform_admin_can_open_platform_console(client, db):
    actor = User.objects.create_user(email="platform-web@example.test", password="Strong-password-123")
    UserPlatformRole.objects.create(user=actor, role=PlatformRole.PLATFORM_ADMIN)
    Tenant.objects.create(name="Console Tenant", slug="console-tenant", status=TenantStatus.ACTIVE)
    client.force_login(actor)

    response = client.get(reverse("webapp:platform-console"))
    assert response.status_code == 200
    assert "Console Tenant" in response.content.decode()


@pytest.mark.django_db
def test_clear_tenant_requires_post_and_removes_selection(client, user, tenant, active_member):
    client.force_login(user)
    session = client.session
    session["supa_tenant_slug"] = tenant.slug
    session.save()

    get_response = client.get(reverse("webapp:clear-tenant"))
    assert get_response.status_code == 405
    assert client.session["supa_tenant_slug"] == tenant.slug

    post_response = client.post(reverse("webapp:clear-tenant"))
    assert post_response.status_code == 302
    assert "supa_tenant_slug" not in client.session


def test_module_route_guard_requires_entitlement_and_role():
    view = require_tenant_module("inventory", roles=["tenant_admin"])(
        lambda request: HttpResponse("ok")
    )
    request = SimpleNamespace(
        user=SimpleNamespace(is_authenticated=True),
        tenant=object(),
        active_membership=SimpleNamespace(role="tenant_admin"),
        enabled_modules=[],
    )
    assert view(request).status_code == 403

    request.enabled_modules = [
        SimpleNamespace(module=SimpleNamespace(key="inventory"))
    ]
    assert view(request).status_code == 200
    request.active_membership.role = "member"
    assert view(request).status_code == 403


@pytest.mark.django_db
def test_logout_is_post_only_and_ends_session(client, user):
    client.force_login(user)
    get_response = client.get(reverse("webapp:logout"))
    assert get_response.status_code == 405
    post_response = client.post(reverse("webapp:logout"))
    assert post_response.status_code == 302
    assert post_response.url == reverse("webapp:login")
    assert "_auth_user_id" not in client.session


def test_web_presentation_assets_are_loaded_from_root_web_tree():
    from django.template.loader import get_template
    from django.contrib.staticfiles import finders

    assert get_template("webapp/base.html") is not None
    stylesheet = finders.find("webapp/app.css")
    assert stylesheet is not None
    assert "/web/static/webapp/app.css" in stylesheet.replace("\\", "/")


@pytest.mark.django_db
def test_malformed_navigation_manifest_is_ignored(client, user, tenant, active_member):
    module = ModuleManifest.objects.create(
        key="inventory", name="Inventory", version="1.0", status=ModuleStatus.INSTALLED,
        manifest={"navigation": [None, "bad", {}, {"label": "Missing URL"}, {
            "label": "Broken role", "url_name": "webapp:tenant-settings", "roles": "tenant_admin"
        }, {
            "label": "Missing route", "url_name": "does-not-exist", "roles": ["tenant_admin"]
        }, {
            "label": "Valid", "url_name": "webapp:tenant-settings", "roles": ["tenant_admin"]
        }]},
    )
    TenantModuleEntitlement.objects.create(
        tenant=tenant, module=module, status=EntitlementStatus.ENABLED
    )
    client.force_login(user)
    session = client.session
    session["supa_tenant_slug"] = tenant.slug
    session.save()

    response = client.get(reverse("webapp:dashboard"))
    assert response.status_code == 200
    body = response.content.decode()
    assert "Valid" in body
    assert "Broken role" not in body
    assert "Missing route" not in body


@pytest.mark.django_db
def test_malformed_settings_manifest_is_ignored(client, user, tenant, active_member):
    module = ModuleManifest.objects.create(
        key="inventory", name="Inventory", version="1.0", status=ModuleStatus.INSTALLED,
        manifest={"settings": [None, "bad", {}, {"label": "No URL", "roles": ["tenant_admin"]},
            {"label": "Invalid roles", "roles": "tenant_admin"},
            {"label": "Valid", "url_name": "webapp:tenant-settings", "roles": ["tenant_admin"]}]},
    )
    TenantModuleEntitlement.objects.create(
        tenant=tenant, module=module, status=EntitlementStatus.ENABLED
    )
    client.force_login(user)
    session = client.session
    session["supa_tenant_slug"] = tenant.slug
    session.save()

    response = client.get(reverse("webapp:tenant-settings"))
    assert response.status_code == 200
    body = response.content.decode()
    assert "Valid" in body
    assert "Invalid roles" not in body
