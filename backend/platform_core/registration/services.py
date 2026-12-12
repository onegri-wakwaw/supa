import logging

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.utils.html import format_html
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from platform_core.models import (
    Membership,
    MembershipStatus,
    RegistrationStatus,
    Tenant,
    TenantRegistrationApplication,
    TenantRegistrationEvent,
    TenantRole,
    User,
)
from platform_core.tenants.services import (
    _require_platform_admin,
    create_tenant,
    tenant_database_scope,
)

logger = logging.getLogger(__name__)


class RegistrationEmailDeliveryError(Exception):
    """Raised when a registration verification email cannot be delivered."""


_TOKEN_SALT = "supa.tenant-registration.email-verification"
_TOKEN_MAX_AGE = 60 * 60 * 24


def _event(application, action, *, actor=None, request=None, metadata=None):
    TenantRegistrationEvent.objects.create(
        application=application,
        actor=actor,
        action=action,
        metadata=metadata or {},
        ip_address=request.META.get("REMOTE_ADDR") if request else None,
        user_agent=request.META.get("HTTP_USER_AGENT", "")[:1000] if request else "",
    )


def verification_path(application):
    """Return the short email-verification path for a registration application."""
    token = signing.TimestampSigner(salt=_TOKEN_SALT).sign(str(application.pk))
    return reverse("webapp:registration-verify-short", kwargs={"token": token})


def verification_url(application, *, base_url=""):
    """Return the absolute verification URL, or a root-relative path without a base."""
    path = verification_path(application)
    base = (base_url or settings.SUPA_PUBLIC_BASE_URL).strip().rstrip("/")
    return f"{base}{path}" if base else path


@transaction.atomic
def submit_registration(
    *, email, password, owner_name, business_name, business_type,
    contact_phone="", request,
):
    email = User.objects.normalize_email(str(email or "").strip()).lower()
    owner_name = str(owner_name or "").strip()
    business_name = str(business_name or "").strip()
    business_type = str(business_type or "").strip()
    if not email or not owner_name or not business_name or not business_type:
        raise ValidationError("Lengkapi seluruh data wajib.")
    if len(owner_name) > 150 or len(business_name) > 180 or len(business_type) > 100:
        raise ValidationError("Salah satu data melebihi batas panjang.")
    if User.objects.filter(email__iexact=email).exists():
        # Avoid disclosing whether an email address already has an account.
        return None

    user = User(email=email, first_name=owner_name, is_active=False)
    validate_password(password, user)
    user.set_password(password)
    user.save()
    application = TenantRegistrationApplication.objects.create(
        applicant=user,
        business_name=business_name,
        business_type=business_type,
        contact_phone=str(contact_phone or "").strip()[:40],
    )
    _event(
        application,
        "registration.submitted",
        request=request,
        metadata={"business_name": business_name},
    )
    verify_path = verification_path(application)
    url = (
        f"{settings.SUPA_PUBLIC_BASE_URL}{verify_path}"
        if settings.SUPA_PUBLIC_BASE_URL
        else request.build_absolute_uri(verify_path)
    )
    try:
        message = (
            "Untuk memverifikasi email Anda, buka tautan berikut:\n\n"
            f"{url}\n\nTautan berlaku 24 jam."
        )
        html_message = format_html(
            '<p>Untuk memverifikasi email Anda, tekan tombol berikut:</p>'
            '<p><a href="{}">Verifikasi alamat email</a></p>'
            '<p>Tautan berlaku 24 jam.</p>',
            url,
        )
        email_message = EmailMultiAlternatives(
            subject="Verifikasi email pendaftaran SUPA",
            body=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[email],
        )
        email_message.attach_alternative(html_message, "text/html")
        email_message.send(fail_silently=False)
    except Exception as exc:
        logger.exception("Failed to send tenant registration verification email")
        raise RegistrationEmailDeliveryError(
            "Email verifikasi belum dapat dikirim."
        ) from exc
    return application


@transaction.atomic
def verify_registration_email(*, token, application_id=None):
    if application_id is None:
        try:
            signed_application_id = signing.TimestampSigner(salt=_TOKEN_SALT).unsign(
                token, max_age=_TOKEN_MAX_AGE
            )
        except signing.SignatureExpired as exc:
            raise ValidationError("Tautan verifikasi telah kedaluwarsa.") from exc
        except signing.BadSignature as exc:
            raise ValidationError("Tautan verifikasi tidak valid.") from exc
        application_id = signed_application_id
    else:
        # Retain support for verification emails sent before the short-link change.
        try:
            payload = signing.loads(token, salt=_TOKEN_SALT, max_age=_TOKEN_MAX_AGE)
        except signing.SignatureExpired as exc:
            raise ValidationError("Tautan verifikasi telah kedaluwarsa.") from exc
        except signing.BadSignature as exc:
            raise ValidationError("Tautan verifikasi tidak valid.") from exc
        if payload.get("application_id") != str(application_id):
            raise ValidationError("Tautan verifikasi tidak valid.")

    try:
        application = (
            TenantRegistrationApplication.objects.select_for_update()
            .select_related("applicant")
            .get(pk=application_id)
        )
    except (ValueError, TypeError, ValidationError) as exc:
        raise ValidationError("Tautan verifikasi tidak valid.") from exc

    if application.status == RegistrationStatus.PENDING_REVIEW:
        return application
    if application.status != RegistrationStatus.PENDING_VERIFICATION:
        raise ValidationError("Permohonan ini tidak dapat diverifikasi.")

    application.applicant.is_active = True
    application.applicant.save(update_fields=("is_active",))
    application.status = RegistrationStatus.PENDING_REVIEW
    application.verified_at = timezone.now()
    application.save(update_fields=("status", "verified_at"))
    _event(application, "registration.email_verified")
    return application

@transaction.atomic
def approve_registration(*, application_id, actor, request=None):
    _require_platform_admin(actor)
    application = (
        TenantRegistrationApplication.objects.select_for_update()
        .select_related("applicant")
        .get(pk=application_id)
    )
    if application.status != RegistrationStatus.PENDING_REVIEW:
        raise ValidationError(
            "Hanya permohonan terverifikasi yang menunggu review dapat disetujui."
        )

    base = slugify(application.business_name)[:80].strip("-") or "tenant"
    slug, suffix = base, 2
    while Tenant.objects.filter(slug=slug).exists():
        tail = f"-{suffix}"
        slug = f"{base[:80 - len(tail)]}{tail}"
        suffix += 1

    tenant = create_tenant(actor=actor, name=application.business_name, slug=slug)
    with tenant_database_scope(tenant.id):
        Membership.objects.create(
            tenant=tenant,
            user=application.applicant,
            role=TenantRole.TENANT_ADMIN,
            status=MembershipStatus.INVITED,
        )

    application.tenant = tenant
    application.status = RegistrationStatus.APPROVED
    application.reviewed_by = actor
    application.reviewed_at = timezone.now()
    application.save(update_fields=("tenant", "status", "reviewed_by", "reviewed_at"))
    _event(
        application,
        "registration.approved",
        actor=actor,
        request=request,
        metadata={"tenant_id": str(tenant.pk), "tenant_slug": tenant.slug},
    )
    return application


@transaction.atomic
def reject_registration(*, application_id, actor, reason, request=None):
    _require_platform_admin(actor)
    application = (
        TenantRegistrationApplication.objects.select_for_update()
        .select_related("applicant")
        .get(pk=application_id)
    )
    if application.status != RegistrationStatus.PENDING_REVIEW:
        raise ValidationError(
            "Hanya permohonan terverifikasi yang menunggu review dapat ditolak."
        )
    reason = str(reason or "").strip()
    if not reason:
        raise ValidationError("Alasan penolakan wajib diisi.")

    application.status = RegistrationStatus.REJECTED
    application.reviewed_by = actor
    application.reviewed_at = timezone.now()
    application.review_reason = reason[:2000]
    application.save(
        update_fields=("status", "reviewed_by", "reviewed_at", "review_reason")
    )
    _event(
        application,
        "registration.rejected",
        actor=actor,
        request=request,
        metadata={"reason": application.review_reason},
    )
    application.applicant.is_active = False
    application.applicant.save(update_fields=("is_active",))
    return application
