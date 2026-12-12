from urllib.parse import urlparse

import pytest
from django.core import mail, signing
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from django.urls import reverse

from platform_core.models import (
    Membership, MembershipStatus, PlatformRole, RegistrationStatus,
    TenantRegistrationApplication, TenantRole, TenantStatus, User, UserPlatformRole,
)
from platform_core.registration.services import (
    approve_registration, reject_registration, verify_registration_email,
)
from platform_core.tenants.services import approve_tenant, transition_tenant_status


@pytest.fixture(autouse=True)
def clear_registration_throttle():
    cache.clear()


PASSWORD = "Strong-password-123"
TOKEN_SALT = "supa.tenant-registration.email-verification"


@pytest.fixture
def platform_admin(db):
    user = User.objects.create_user(email="registration-admin@example.test", password=PASSWORD)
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
            "password": PASSWORD,
            "password_confirm": PASSWORD,
        })
    assert response.status_code == 200
    return TenantRegistrationApplication.objects.get(
        applicant__email="owner-registration@example.test"
    )


def test_registration_email_delivery_failure_returns_503_and_rolls_back(
    client, db, monkeypatch
):
    def fail_to_send_email(self, **kwargs):
        raise OSError("SMTP server is unavailable")

    monkeypatch.setattr(
        "platform_core.registration.services.EmailMultiAlternatives.send", fail_to_send_email
    )
    response = client.post(reverse("webapp:register"), {
        "owner_name": "Pemilik",
        "email": "smtp-failure@example.test",
        "business_name": "Usaha SMTP",
        "business_type": "Produksi",
        "password": PASSWORD,
        "password_confirm": PASSWORD,
    })

    assert response.status_code == 503
    assert b"email verifikasi gagal dikirim" in response.content.lower()
    assert not User.objects.filter(email="smtp-failure@example.test").exists()
    assert not TenantRegistrationApplication.objects.filter(
        applicant__email="smtp-failure@example.test"
    ).exists()


def verify(application):
    token = signing.dumps({"application_id": str(application.pk)}, salt=TOKEN_SALT)
    return verify_registration_email(application_id=application.pk, token=token)


@pytest.mark.django_db
def test_registration_form_renders_fields_in_two_column_grid(client):
    response = client.get(reverse("webapp:register"))
    assert response.status_code == 200
    html = response.content.decode()
    start = html.index('<div class="form-grid">')
    end = html.index("Kirim pendaftaran", start)
    grid = html[start:end]
    for name in (
        "owner_name",
        "email",
        "business_name",
        "business_type",
        "contact_phone",
        "password",
        "password_confirm",
    ):
        assert f'name="{name}"' in grid
    assert 'name="website"' not in grid


@pytest.mark.django_db
def test_public_registration_creates_inactive_account_and_sends_verification(client, application):
    assert application.status == RegistrationStatus.PENDING_VERIFICATION
    assert application.applicant.is_active is False
    assert len(mail.outbox) == 1
    assert "app/register/verify/" in mail.outbox[0].body


@pytest.mark.django_db
def test_verification_email_uses_configured_canonical_origin(client):
    with override_settings(
        EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        SUPA_PUBLIC_BASE_URL="https://supa.example.test",
    ):
        response = client.post(reverse("webapp:register"), {
            "owner_name": "Pemilik",
            "email": "canonical@example.test",
            "business_name": "Usaha",
            "business_type": "Produksi",
            "password": PASSWORD,
            "password_confirm": PASSWORD,
        })
    assert response.status_code == 200
    assert len(mail.outbox) == 1
    assert "https://supa.example.test/app/register/verify/" in mail.outbox[0].body


@pytest.mark.django_db
def test_verification_email_contains_clickable_html_link_and_short_path(client, application):
    message = mail.outbox[-1]
    assert len(message.alternatives) == 1
    html_body, content_type = message.alternatives[0]
    assert content_type == "text/html"
    assert 'href="' in html_body
    assert "/app/register/verify/" in html_body
    # The new URL carries the signed application id only once.
    assert str(application.pk) in html_body
    assert html_body.count(str(application.pk)) == 1


@pytest.mark.django_db
def test_compact_verification_route_requires_post_and_activates_account(client, application):
    token = signing.TimestampSigner(salt=TOKEN_SALT).sign(str(application.pk))
    url = reverse("webapp:registration-verify-short", kwargs={"token": token})

    get_response = client.get(url)
    application.refresh_from_db()
    assert get_response.status_code == 200
    assert application.status == RegistrationStatus.PENDING_VERIFICATION
    assert application.applicant.is_active is False

    post_response = client.post(url)
    application.refresh_from_db()
    assert post_response.status_code == 200
    assert b"Email berhasil diverifikasi" in post_response.content
    assert application.status == RegistrationStatus.PENDING_REVIEW
    assert application.applicant.is_active is True


@pytest.mark.django_db
def test_verification_email_get_does_not_activate_account(client, application):
    token = signing.dumps({"application_id": str(application.pk)}, salt=TOKEN_SALT)
    url = reverse(
        "webapp:registration-verify",
        kwargs={"application_id": application.pk, "token": token},
    )
    response = client.get(url)
    application.refresh_from_db()
    assert response.status_code == 200
    assert b"Verifikasi email" in response.content
    assert application.status == RegistrationStatus.PENDING_VERIFICATION
    assert application.applicant.is_active is False


@pytest.mark.django_db
def test_verification_requires_explicit_post(client, application):
    token = signing.dumps({"application_id": str(application.pk)}, salt=TOKEN_SALT)
    url = reverse(
        "webapp:registration-verify",
        kwargs={"application_id": application.pk, "token": token},
    )
    response = client.post(url)
    application.refresh_from_db()
    assert response.status_code == 200
    assert b"Email berhasil diverifikasi" in response.content
    assert application.status == RegistrationStatus.PENDING_REVIEW
    assert application.applicant.is_active is True


@pytest.mark.django_db
def test_email_verification_moves_application_to_review_without_workspace(application):
    verified = verify(application)
    assert verified.status == RegistrationStatus.PENDING_REVIEW
    assert verified.applicant.is_active is True
    assert not Membership.objects.filter(user=verified.applicant).exists()


@pytest.mark.django_db
def test_verification_link_is_idempotent(application):
    token = signing.dumps({"application_id": str(application.pk)}, salt=TOKEN_SALT)
    first = verify_registration_email(application_id=application.pk, token=token)
    second = verify_registration_email(application_id=application.pk, token=token)
    assert first.pk == second.pk
    assert first.events.filter(action="registration.email_verified").count() == 1


@pytest.mark.django_db
def test_unverified_account_cannot_login(client, application):
    assert not client.login(email=application.applicant.email, password=PASSWORD)


@pytest.mark.django_db
def test_duplicate_email_is_rejected(client, application):
    response = client.post(reverse("webapp:register"), {
        "owner_name": "Pemilik Kedua",
        "email": application.applicant.email,
        "business_name": "Usaha Kedua",
        "business_type": "Budidaya",
        "password": PASSWORD,
        "password_confirm": PASSWORD,
    })
    assert response.status_code == 200
    assert b"Periksa email Anda" in response.content
    assert TenantRegistrationApplication.objects.count() == 1
    assert len(mail.outbox) == 1


@pytest.mark.django_db
def test_honeypot_submission_is_silently_ignored(client):
    response = client.post(reverse("webapp:register"), {
        "owner_name": "Bot",
        "email": "bot@example.test",
        "business_name": "Bot business",
        "business_type": "Spam",
        "password": PASSWORD,
        "password_confirm": PASSWORD,
        "website": "https://spam.example",
    })
    assert response.status_code == 200
    assert b"Periksa email" in response.content
    assert not User.objects.filter(email="bot@example.test").exists()


@pytest.mark.django_db
def test_registration_is_rate_limited_per_ip(client):
    for _ in range(10):
        response = client.post(reverse("webapp:register"), {"email": ""})
        assert response.status_code == 200
    limited = client.post(reverse("webapp:register"), {"email": ""})
    assert limited.status_code == 429


@pytest.mark.django_db
def test_registration_is_rate_limited_per_email(client):
    for _ in range(5):
        response = client.post(reverse("webapp:register"), {"email": "repeat@example.test"})
        assert response.status_code == 200
    limited = client.post(reverse("webapp:register"), {"email": "repeat@example.test"})
    assert limited.status_code == 429


@pytest.mark.django_db
def test_password_confirmation_must_match(client):
    response = client.post(reverse("webapp:register"), {
        "owner_name": "Pemilik",
        "email": "mismatch@example.test",
        "business_name": "Usaha",
        "business_type": "Budidaya",
        "password": PASSWORD,
        "password_confirm": "Different-password-123",
    })
    assert response.status_code == 200
    assert not User.objects.filter(email="mismatch@example.test").exists()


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

    other_user = User.objects.create_user(email="other-invite@example.test", password=PASSWORD)
    other_invite = Membership.objects.create(
        tenant=approved.tenant,
        user=other_user,
        role=TenantRole.MEMBER,
        status=MembershipStatus.INVITED,
    )
    assert client.login(email=application.applicant.email, password=PASSWORD)
    denied = client.post(
        reverse("webapp:switch-tenant"), {"tenant": approved.tenant.slug}
    )
    assert denied.status_code == 200
    assert "supa_tenant_slug" not in client.session

    approve_tenant(tenant_id=approved.tenant_id, actor=platform_admin)
    membership.refresh_from_db()
    other_invite.refresh_from_db()
    assert membership.status == MembershipStatus.ACTIVE
    assert other_invite.status == MembershipStatus.INVITED
    allowed = client.post(
        reverse("webapp:switch-tenant"), {"tenant": approved.tenant.slug}
    )
    assert allowed.status_code == 302


@pytest.mark.django_db
def test_transition_to_active_also_activates_only_registration_owner(application, platform_admin):
    verify(application)
    approved = approve_registration(application_id=application.pk, actor=platform_admin)
    transition_tenant_status(
        actor=platform_admin,
        tenant_id=approved.tenant_id,
        target_status=TenantStatus.ACTIVE,
    )
    membership = Membership.objects.get(tenant=approved.tenant, user=application.applicant)
    assert membership.status == MembershipStatus.ACTIVE


@pytest.mark.django_db
def test_rejection_requires_reason_and_preserves_audit(application, platform_admin):
    verify(application)
    with pytest.raises(ValidationError):
        reject_registration(
            application_id=application.pk, actor=platform_admin, reason=" "
        )
    rejected = reject_registration(
        application_id=application.pk,
        actor=platform_admin,
        reason="Data usaha tidak lengkap",
    )
    assert rejected.status == RegistrationStatus.REJECTED
    assert rejected.applicant.is_active is False
    assert rejected.events.filter(action="registration.rejected").exists()


@pytest.mark.django_db
def test_non_platform_user_cannot_review_application(application):
    user = User.objects.create_user(email="ordinary-reviewer@example.test", password=PASSWORD)
    with pytest.raises(PermissionError):
        approve_registration(application_id=application.pk, actor=user)


@pytest.mark.django_db
def test_platform_admin_can_review_queue_but_regular_user_cannot(client, platform_admin, application):
    client.force_login(platform_admin)
    response = client.get(reverse("webapp:platform-registrations"))
    assert response.status_code == 200
    assert application.business_name in response.content.decode()

    ordinary = User.objects.create_user(email="ordinary-portal@example.test", password=PASSWORD)
    client.force_login(ordinary)
    assert client.get(reverse("webapp:platform-registrations")).status_code == 403


@pytest.mark.django_db
def test_verified_applicant_login_shows_review_status(client, application):
    verify(application)
    response = client.post(reverse("webapp:login"), {
        "username": application.applicant.email,
        "password": PASSWORD,
    })
    assert response.status_code == 302
    assert response.url == reverse("webapp:registration-status")
    status_page = client.get(reverse("webapp:registration-status"))
    assert status_page.status_code == 200
    assert "menunggu pemeriksaan" in status_page.content.decode().lower()


@pytest.mark.django_db
def test_approved_applicant_waits_for_tenant_activation(client, application, platform_admin):
    verify(application)
    approved = approve_registration(application_id=application.pk, actor=platform_admin)
    assert client.login(email=application.applicant.email, password=PASSWORD)
    response = client.get(reverse("webapp:registration-status"))
    assert response.status_code == 200
    assert "menunggu aktivasi" in response.content.decode().lower()
    assert approved.tenant.status == TenantStatus.PENDING


@pytest.mark.django_db
def test_verification_link_command_prints_link_that_verifies_application(
    capsys, client, application
):
    with override_settings(DEBUG=True, SUPA_PUBLIC_BASE_URL=""):
        call_command("registration_verification_link", application.applicant.email)
    url = capsys.readouterr().out.strip()

    assert url.startswith("http://127.0.0.1:8765/app/register/verify/")
    response = client.post(urlparse(url).path)
    assert response.status_code == 200
    application.refresh_from_db()
    assert application.status == RegistrationStatus.PENDING_REVIEW
    assert application.applicant.is_active is True


@pytest.mark.django_db
def test_verification_link_command_prefers_public_base_url(capsys, application):
    with override_settings(DEBUG=True, SUPA_PUBLIC_BASE_URL="https://supa.example.test"):
        call_command(
            "registration_verification_link", application.applicant.email.upper()
        )

    url = capsys.readouterr().out.strip()
    assert url.startswith("https://supa.example.test/app/register/verify/")


@pytest.mark.django_db
def test_verification_link_command_is_disabled_outside_debug(application):
    with override_settings(DEBUG=False), pytest.raises(CommandError, match="DEBUG"):
        call_command("registration_verification_link", application.applicant.email)


@pytest.mark.django_db
def test_verification_link_command_rejects_missing_or_already_verified_email(application):
    with override_settings(DEBUG=True):
        with pytest.raises(CommandError, match="No registration awaiting"):
            call_command("registration_verification_link", "missing@example.test")

        verify(application)
        with pytest.raises(CommandError, match="No registration awaiting"):
            call_command("registration_verification_link", application.applicant.email)
