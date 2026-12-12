import hashlib

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from platform_core.models import RegistrationStatus, TenantRegistrationApplication, TenantStatus
from platform_core.registration.services import (
    RegistrationEmailDeliveryError,
    submit_registration,
    verify_registration_email,
)
from .forms import TenantRegistrationForm

_REGISTRATION_WINDOW_SECONDS = 60 * 60
_IP_REGISTRATION_LIMIT = 10
_EMAIL_REGISTRATION_LIMIT = 5


def _increment_rate_limit(key):
    if cache.add(key, 1, timeout=_REGISTRATION_WINDOW_SECONDS):
        return 1
    try:
        return cache.incr(key)
    except ValueError:
        cache.add(key, 1, timeout=_REGISTRATION_WINDOW_SECONDS)
        return 1


def _registration_rate_limited(request, email):
    ip = request.META.get("REMOTE_ADDR", "unknown")
    ip_digest = hashlib.sha256(ip.encode("utf-8")).hexdigest()
    if _increment_rate_limit(f"supa:registration:ip:{ip_digest}") > _IP_REGISTRATION_LIMIT:
        return True
    normalized_email = str(email or "").strip().lower()
    if normalized_email:
        email_digest = hashlib.sha256(normalized_email.encode("utf-8")).hexdigest()
        if _increment_rate_limit(f"supa:registration:email:{email_digest}") > _EMAIL_REGISTRATION_LIMIT:
            return True
    return False


def _registration_submitted(request):
    return render(request, "webapp/registration_submitted.html")


@require_http_methods(["GET", "POST"])
def register(request):
    if request.user.is_authenticated:
        return redirect("webapp:dashboard")
    form = TenantRegistrationForm(request.POST or None)
    if request.method == "POST":
        posted_email = request.POST.get("email", "")
        if _registration_rate_limited(request, posted_email):
            form.add_error(None, "Terlalu banyak percobaan. Silakan coba kembali nanti.")
            return render(request, "webapp/register.html", {"form": form}, status=429)
    if request.method == "POST" and form.is_valid():
        if form.cleaned_data.get("website"):
            return _registration_submitted(request)
        try:
            submit_registration(
                email=form.cleaned_data["email"],
                password=form.cleaned_data["password"],
                owner_name=form.cleaned_data["owner_name"],
                business_name=form.cleaned_data["business_name"],
                business_type=form.cleaned_data["business_type"],
                contact_phone=form.cleaned_data["contact_phone"],
                request=request,
            )
        except ValidationError as exc:
            form.add_error(None, exc)
        except RegistrationEmailDeliveryError:
            form.add_error(
                None,
                "Pendaftaran belum dapat diproses karena email verifikasi gagal dikirim. "
                "Silakan coba kembali beberapa saat lagi.",
            )
            return render(request, "webapp/register.html", {"form": form}, status=503)
        else:
            return _registration_submitted(request)
    return render(request, "webapp/register.html", {"form": form})


@require_http_methods(["GET", "POST"])
def verify_registration(request, token, application_id=None):
    if request.method == "GET":
        return render(request, "webapp/registration_confirm.html")

    try:
        verify_registration_email(application_id=application_id, token=token)
    except (ValidationError, TenantRegistrationApplication.DoesNotExist) as exc:
        return render(
            request,
            "webapp/registration_result.html",
            {"success": False, "message": str(exc)},
        )
    return render(
        request,
        "webapp/registration_result.html",
        {
            "success": True,
            "message": (
                "Email berhasil diverifikasi. Permohonan Anda menunggu "
                "pemeriksaan Platform Admin."
            ),
        },
    )


@login_required
def registration_status(request):
    application = get_object_or_404(
        TenantRegistrationApplication.objects.select_related("tenant"),
        applicant=request.user,
    )
    if (
        application.status == RegistrationStatus.APPROVED
        and application.tenant
        and application.tenant.status == TenantStatus.ACTIVE
    ):
        return redirect("webapp:switch-tenant")
    return render(
        request,
        "webapp/registration_status.html",
        {"application": application},
    )
