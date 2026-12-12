"""Process one recoverable device certificate intent with the configured test issuer."""
from django.core.management.base import BaseCommand, CommandError

from platform_core.devices.enrollment import process_issuance_intent
from platform_core.devices.step_ca import StepCaConfig, StepCaIssuer, StepCaTrustVerifier
from platform_core.models import DeviceIssuanceIntent


class Command(BaseCommand):
    help = "Process or reconcile one device certificate issuance intent using configured step-ca."

    def add_arguments(self, parser):
        parser.add_argument("--tenant-id", required=True)
        parser.add_argument("--intent-id", required=True)

    def handle(self, *args, **options):
        try:
            config = StepCaConfig.from_environment()
            issuer = StepCaIssuer(config)
            verifier = StepCaTrustVerifier(config.root_certificate_path)
            intent = process_issuance_intent(
                tenant_id=options["tenant_id"],
                intent_id=options["intent_id"],
                issuer=issuer,
                verifier=verifier,
            )
        except KeyError as error:
            raise CommandError(f"Required step-ca configuration is missing: {error.args[0]}") from None
        except (OSError, ValueError) as error:
            raise CommandError(f"step-ca worker could not initialize: {error}") from None
        except DeviceIssuanceIntent.DoesNotExist as error:
            raise CommandError(str(error)) from None

        # Do not emit CSR, bearer token, certificate bulk data, issuer error strings,
        # or CA signing material in command output.
        self.stdout.write(
            f"intent_id={intent.id} status={intent.status} "
            f"attempts={intent.attempts} last_error_code={intent.last_error_code or 'none'}"
        )
