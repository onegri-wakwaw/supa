from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from platform_core.models import RegistrationStatus, TenantRegistrationApplication
from platform_core.registration.services import verification_url

DEFAULT_BASE_URL = "http://127.0.0.1:8765"


class Command(BaseCommand):
    help = (
        "Print the email-verification link for a pending tenant registration. "
        "Development shortcut; disabled when DEBUG is false."
    )

    def add_arguments(self, parser):
        parser.add_argument("email", help="Applicant email address.")
        parser.add_argument(
            "--base-url",
            default="",
            help=(
                "Origin used in the link. Defaults to SUPA_PUBLIC_BASE_URL, "
                f"then {DEFAULT_BASE_URL}."
            ),
        )

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("This development shortcut is disabled when DEBUG is false.")

        email = options["email"].strip()
        application = (
            TenantRegistrationApplication.objects.select_related("applicant")
            .filter(
                applicant__email__iexact=email,
                status=RegistrationStatus.PENDING_VERIFICATION,
            )
            .order_by("-created_at")
            .first()
        )
        if application is None:
            raise CommandError(
                f"No registration awaiting email verification exists for {email!r}."
            )

        base_url = (
            options["base_url"].strip() or settings.SUPA_PUBLIC_BASE_URL or DEFAULT_BASE_URL
        )
        self.stdout.write(verification_url(application, base_url=base_url))
