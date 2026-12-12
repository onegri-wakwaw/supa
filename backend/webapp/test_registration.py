import pytest
from django.core import mail
from django.core import signing
from django.core.exceptions import ValidationError
from django.test import override_settings
from django.urls import reverse

from platform_core.models import (
    Membership, MembershipStatus, PlatformRole, RegistrationStatus, Tenant,
    TenantRegistrationApplication, TenantRole, TenantStatus, User, UserPlatformRole,
)
from platform_core.registration.services import (
    approve_registration, reject_registration, verify_registration_email,
)
from platform_core.tenants.services import approve_tenant


@pytest.fixture
def platform_admin(db):
    user = User.objects.create_user(email="registration-admin@example.test", password="Strong-password-123")
    UserPlatformRole.objects.create(user=user, role=PlatformRole.PLATFORM_ADMIN)
    return user


@pytest.fixture
def application(client, db):
    with override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
        response = client.post(reverse("webapp:register"), {
            "owner_name": "Pemilik Usaha",
            "email": "owner-registration@example.test",
            "business_name": "Jamur Makmur",
            "business_type": "Budidaya jamur",
            "contact_phone": "081234567890",
            "password": "Strong-password-123",
            "password_confirm": "Strong-password-123",
        })
    assert response.status_code == 200
    return TenantRegistrationApplication.objects.get(applicant__email="owner-registration@example.test")


def verify(application):
    token = signing.dumps({"application_id": str(application.pk)}, salt="supa.tenant-registration.email-verification")
    return verify_registration_email(application_id=application.pk, token=token)


@pytest.mark.django_db
def test_public_registration_creates_inactive_account_and_sends_verification(client, application):
    assert application.status == RegistrationStatus.PENDING_VERIFICATION
    assert application.applicant.is_active is False
    assert len(mail.outbox) == 1
    assert "app/register/verify/" in mail.outbox[0].body


@pytest.mark.django_db
def test_email_verification_moves_application_to_review_without_workspace(application):
    verified = verify(application)
    assert verified.status == RegistrationStatus.PENDING_REVIEW
    assert verified.applicant.is_active is True
    assert not Membership.objects.filter(user=verified.applicant).exists()


@pytest.mark.django_db
def test_unverified_account_cannot_login(client, application):
    assert not client.login(email=application.applicant.email, password="Strong-password-123")


@pytest.mark.django_db
def test_duplicate_email_is_rejected(client, application):
    response = client.post(reverse("webapp:register"), {
        "owner_name": "Pemilik Kedua", "email": application.applicant.email,
        "business_name": "Usaha Kedua", "business_type": "Budidaya",
        "password": "Strong-password-123", "password_confirm": "Strong-password-123",
    })
    assert response.status_code == 200
    assert TenantRegistrationApplication.objects.count() == 1


@pytest.mark.django_db
def test_platform_approval_creates_pending_tenant_and_invited_owner(application, platform_admin):
    verify(application)
    approved = approve_registration(application_id=application.pk, actor=platform_admin)
    tenant = approved.tenant
    assert tenant.status == TenantStatus.PENDING
    membership = Membership.objects.get(tenant=tenant, user=application.applicant)
    assert membership.role == TenantRole.TENANT_ADMIN
    assert membership.status == MembershipStatus.INVITED


@pytest.mark.django_db
def test_workspace_access_starts_only_after_tenant_activation(application, platform_admin, client):
    verify(application)
    approved = approve_registration(application_id=application.pk, actor=platform_admin)
    membership = Membership.objects.get(tenant=approved.tenant, user=application.applicant)
    assert membership.status == MembershipStatus.INVITED
    other_user = User.objects.create_user(email="other-invite@example.test", password="Strong-password-123")
    other_invite = Membership.objects.create(
        tenant=approved.tenant, user=other_user, role=TenantRole.MEMBER,
        status=MembershipStatus.INVITED,
    )
    assert client.login(email=application.applicant.email, password="Strong-password-123")
    denied = client.post(reverse("webapp:switch-tenant"), {"tenant": approved.tenant.slug})
    assert denied.status_code == 200
    assert "supa_tenant_slug" not in client.session
    activated = approve_tenant(tenant_id=approved.tenant_id, actor=platform_admin)
    assert activated.status == TenantStatus.ACTIVE
    membership.refresh_from_db()
    assert membership.status == MembershipStatus.ACTIVE
    other_invite.refresh_from_db()
    assert other_invite.status == MembershipStatus.INVITED
    allowed = client.post(reverse("webapp:switch-tenant"), {"tenant": approved.tenant.slug})
    assert allowed.status_code == 302


@pytest.mark.django_db
def test_rejection_requires_reason_and_preserves_audit(application, platform_admin):
    verify(application)
    with pytest.raises(ValidationError):
        reject_registration(application_id=application.pk, actor=platform_admin, reason=" ")
    rejected = reject_registration(
        application_id=application.pk, actor=platform_admin, reason="Data usaha tidak lengkap"
    )
    assert rejected.status == RegistrationStatus.REJECTED
    assert rejected.applicant.is_active is False
    assert rejected.events.filter(action="registration.rejected").exists()


@pytest.mark.django_db
def test_non_platform_user_cannot_review_application(application):
    user = User.objects.create_user(email="ordinary-reviewer@example.test", password="Strong-password-123")
    with pytest.raises(PermissionError):
        approve_registration(application_id=application.pk, actor=user)
