import pytest
from django.urls import reverse

from platform_core.models import (
    AuditEvent, PlatformRole, Tenant,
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


@pytest.mark.django_db
def test_public_landing_uses_lunafold_without_bootstrap(client):
    response = client.get(reverse("home"))
    body = response.content.decode()
    assert response.status_code == 200
    assert 'href="/static/webapp/app.css"' in body
    assert "bootstrap" not in body.lower()
    assert "lp-hero" in body
    assert "button-primary" in body


@pytest.mark.django_db
def test_platform_pages_use_shared_lunafold_layout(client, platform_admin, tenant):
    client.force_login(platform_admin)
    for url_name in ("platform-console", "platform-tenants"):
        response = client.get(reverse(f"webapp:{url_name}"))
        body = response.content.decode()
        assert response.status_code == 200
        assert 'href="/static/webapp/app.css"' in body
        assert "bootstrap" not in body.lower()
        assert "portal-shell" in body
        assert "button-primary" in body or "button-secondary" in body


def test_compiled_lunafold_stylesheet_contains_required_design_tokens_and_components():
    from django.contrib.staticfiles import finders
    from pathlib import Path

    stylesheet = finders.find("webapp/app.css")
    assert stylesheet is not None
    css = Path(stylesheet).read_text(encoding="utf-8")
    for selector in (
        "--canvas", "--surface", "--accent", "--font-heading",
        ".lp-hero", ".dock", ".metric-card", ".panel",
        ".data-table", ".button-primary",
    ):
        assert selector in css


def test_web_templates_do_not_reintroduce_bootstrap_framework_classes():
    import re
    from pathlib import Path

    template_root = Path(__file__).resolve().parents[2] / "web" / "templates" / "webapp"
    legacy_classes = re.compile(
        r'class="[^"]*?(?:^|\\s)(?:btn|container|row|card|col-(?:sm|md|lg|xl)-\\d+|'
        r'form-control|form-select|text-secondary|d-flex|justify-content-[a-z-]+|'
        r'align-items-[a-z-]+|mb-[0-5]|mt-[0-5]|p-[0-5])(?:\\s|")'
    )
    for template in template_root.rglob("*.html"):
        source = template.read_text(encoding="utf-8")
        assert "bootstrap" not in source.lower(), str(template)
        assert legacy_classes.search(source) is None, str(template)
