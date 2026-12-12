from django.core.exceptions import ValidationError
from django.contrib.auth.decorators import login_required\nfrom django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods

from platform_core.models import RegistrationStatus, TenantRegistrationApplication, TenantStatus
from platform_core.registration.services import (
    submit_registration,
    verify_registration_email,
)
from .forms import TenantRegistrationForm


@require_http_methods(["GET", "POST"])
def register(request):
    if request.user.is_authenticated:
        return redirect("webapp:dashboard")
    form = TenantRegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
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
        else:
            return render(request, "webapp/registration_submitted.html")
    return render(request, "webapp/register.html", {"form": form})


@require_GET
def verify_registration(request, application_id, token):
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
