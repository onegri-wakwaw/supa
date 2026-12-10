"""Activate one issued device credential after re-validating its bound intent."""
import os
from pathlib import Path

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ObjectDoesNotExist

from platform_core.devices.activation import activate_issued_device_credential
from platform_core.devices.models import DeviceIssuanceIntent
from platform_core.devices.step_ca import StepCaTrustVerifier
from platform_core.models import Tenant, User
from platform_core.tenants.services import tenant_database_scope


class Command(BaseCommand):
    help = "Activate one pending device credential bound to a verified issuance intent."

    def add_arguments(self, parser):
        parser.add_argument("--tenant-id", required=True)
        parser.add_argument(
            "--credential-id",
            default="",
            help="Optional credential UUID; defaults to the intent's bound credential.",
        )
        parser.add_argument("--intent-id", required=True)
        parser.add_argument(
            "--device-id",
            default="",
            help="Optional Device UUID that must match the credential's device.",
        )
        parser.add_argument(
            "--actor-email",
            default="",
            help="Optional existing user credited with the activation audit event.",
        )

    def handle(self, *args, **options):
        try:
            tenant = Tenant.objects.get(pk=options["tenant_id"])
        except (Tenant.DoesNotExist, ValidationError, ValueError) as error:
            raise CommandError("The tenant is unavailable.") from error

        actor = None
        if options["actor_email"]:
            try:
                actor = User.objects.get(email=options["actor_email"], is_active=True)
            except User.DoesNotExist as error:
                raise CommandError("The activation actor is unavailable.") from error

        root_path = Path(os.environ.get("SUPA_STEP_CA_ROOT_CERTIFICATE", ""))
        if not root_path.is_file():
            raise CommandError("SUPA_STEP_CA_ROOT_CERTIFICATE must name the pinned step-ca root PEM.")

        credential_id = options["credential_id"] or None
        if credential_id is None:
            try:
                with tenant_database_scope(tenant.id):
                    intent = DeviceIssuanceIntent.objects.filter(
                        pk=options["intent_id"], tenant=tenant
                    ).only("bound_credential_id").first()
            except (ValidationError, ValueError) as error:
                raise CommandError("The issuance intent ID is invalid.") from error
            if intent is None or intent.bound_credential_id is None:
                raise CommandError("The issuance intent has no bound credential to activate.")
            credential_id = intent.bound_credential_id

        try:
            verifier = StepCaTrustVerifier(root_path)
            credential = activate_issued_device_credential(
                credential_id=credential_id,
                tenant=tenant,
                intent_id=options["intent_id"],
                verifier=verifier,
                actor=actor,
                device_id=options["device_id"] or None,
            )
        except ObjectDoesNotExist:
            raise CommandError("The credential or issuance intent is unavailable.") from None
        except (PermissionDenied, ValidationError, ValueError, OSError) as error:
            raise CommandError(f"Credential activation failed: {error}") from None

        self.stdout.write(
            f"credential_id={credential.id} status={credential.status} "
            f"intent_id={options['intent_id']}"
        )
