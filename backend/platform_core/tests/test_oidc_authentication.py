import pytest
from django.test import override_settings
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.test import APIClient

from platform_core.authentication import authenticate_bearer_token
from platform_core.models import ExternalIdentity, Membership, MembershipStatus, Tenant, TenantStatus, User


@pytest.fixture
def oidc_user(db):
    return User.objects.create_user(email="oidc-user@example.test", password="unused")


@pytest.fixture
def oidc_identity(oidc_user):
    return ExternalIdentity.objects.create(
        user=oidc_user,
        issuer="https://sso.example.test/application/o/supa/",
        subject="authentik-subject-123",
    )


@pytest.mark.django_db
@override_settings(
    SUPA_OIDC_ISSUER="https://sso.example.test/application/o/supa/",
    SUPA_OIDC_AUDIENCE="supa-android",
    SUPA_OIDC_JWKS_URL="https://sso.example.test/application/o/supa/jwks/",
)
def test_verified_subject_resolves_only_explicitly_linked_user(monkeypatch, oidc_user, oidc_identity):
    monkeypatch.setattr(
        "platform_core.authentication.verify_access_token",
        lambda token: {"iss": "https://sso.example.test/application/o/supa/", "sub": "authentik-subject-123"},
    )
    user, claims = authenticate_bearer_token("signed-token")
    assert user.pk == oidc_user.pk
    assert claims["sub"] == "authentik-subject-123"


@pytest.mark.django_db
@override_settings(
    SUPA_OIDC_ISSUER="https://sso.example.test/application/o/supa/",
    SUPA_OIDC_AUDIENCE="supa-android",
    SUPA_OIDC_JWKS_URL="https://sso.example.test/application/o/supa/jwks/",
)
def test_unknown_subject_is_not_auto_provisioned(monkeypatch):
    monkeypatch.setattr(
        "platform_core.authentication.verify_access_token",
        lambda token: {"iss": "https://sso.example.test/application/o/supa/", "sub": "unlinked-subject"},
    )
    with pytest.raises(AuthenticationFailed, match="not linked"):
        authenticate_bearer_token("signed-token")
    assert User.objects.count() == 0


@pytest.mark.django_db
def test_bearer_authentication_sets_tenant_context_before_rls_middleware(oidc_user, monkeypatch):
    tenant = Tenant.objects.create(name="OIDC tenant", slug="oidc-tenant", status=TenantStatus.ACTIVE)
    Membership.objects.create(user=oidc_user, tenant=tenant, status=MembershipStatus.ACTIVE)
    monkeypatch.setattr(
        "platform_core.authentication.authenticate_bearer_token",
        lambda token: (oidc_user, {"sub": "authentik-subject-123"}),
    )
    client = APIClient()
    response = client.get(
        "/api/v1/tenants/",
        HTTP_AUTHORIZATION="Bearer test-token",
        HTTP_X_TENANT_SLUG=tenant.slug,
    )
    assert response.status_code == 200
    assert response.data["count"] == 1
