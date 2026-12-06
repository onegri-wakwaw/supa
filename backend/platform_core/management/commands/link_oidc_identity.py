from django.core.management.base import BaseCommand, CommandError

from platform_core.models import ExternalIdentity, User


class Command(BaseCommand):
    help = "Explicitly link an Authentik issuer/subject pair to an existing SUPA user."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        parser.add_argument("--issuer", required=True)
        parser.add_argument("--subject", required=True)

    def handle(self, *args, **options):
        email = options["email"].strip().lower()
        issuer = options["issuer"].strip()
        subject = options["subject"].strip()
        if not issuer.startswith("https://"):
            raise CommandError("--issuer must be the exact HTTPS issuer from OIDC discovery.")
        if not subject:
            raise CommandError("--subject must not be empty.")

        try:
            user = User.objects.get(email=email)
        except User.DoesNotExist as exc:
            raise CommandError(f"No existing SUPA user has email {email!r}.") from exc

        identity, created = ExternalIdentity.objects.get_or_create(
            issuer=issuer,
            subject=subject,
            defaults={"user": user},
        )
        if not created and identity.user_id != user.pk:
            raise CommandError("This issuer/subject is already linked to another SUPA user.")
        if not created:
            self.stdout.write(self.style.WARNING("Identity was already linked; no change made."))
            return
        self.stdout.write(self.style.SUCCESS(f"Linked {issuer} / {subject} to {email}."))
