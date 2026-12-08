from uuid import UUID

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from ..iam.permissions import IsPlatformAdmin
from .enrollment import (
    create_enrollment_authorization,
    get_issued_certificate_chain,
    get_issuance_intent,
    get_submitted_certificate_chain,
    submit_enrollment_csr,
)


def _correlation_id(request):
    value = request.headers.get("X-Correlation-ID")
    if not value:
        return None
    try:
        return UUID(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError({"correlation_id": "Must be a UUID."}) from exc


_AUTHORIZATION_IDEMPOTENCY_KEY = OpenApiParameter(
    name="Idempotency-Key",
    type=OpenApiTypes.STR,
    location=OpenApiParameter.HEADER,
    required=True,
    description="Unique per authorization grant. Reuse is rejected because the bearer token cannot be recovered or replayed.",
)
_ENROLLMENT_IDEMPOTENCY_KEY = OpenApiParameter(
    name="Idempotency-Key",
    type=OpenApiTypes.STR,
    location=OpenApiParameter.HEADER,
    required=True,
    description="An exact replay of the same authorization and CSR returns the existing intent.",
)


class EnrollmentSubmissionSerializer(serializers.Serializer):
    enrollment_token = serializers.CharField(max_length=256, trim_whitespace=False)
    csr_pem = serializers.CharField(max_length=16 * 1024, trim_whitespace=False)


class EnrollmentTokenSerializer(serializers.Serializer):
    enrollment_token = serializers.CharField(max_length=256, trim_whitespace=False)


class EnrollmentAuthorizationView(APIView):
    permission_classes = [IsAuthenticated, IsPlatformAdmin]

    @extend_schema(
        operation_id="device_enrollment_authorization_create",
        request=None,
        parameters=[_AUTHORIZATION_IDEMPOTENCY_KEY],
        responses={
            201: inline_serializer(
                name="DeviceEnrollmentAuthorizationResponse",
                fields={
                    "authorization_id": serializers.UUIDField(),
                    "enrollment_token": serializers.CharField(),
                    "expires_at": serializers.DateTimeField(),
                },
            )
        },
    )
    def post(self, request, tenant_id, device_id):
        try:
            tenant_uuid = UUID(str(tenant_id))
            device_uuid = UUID(str(device_id))
        except (TypeError, ValueError) as exc:
            raise NotFound("The assigned device is unavailable.") from exc
        try:
            authorization, token = create_enrollment_authorization(
                actor=request.user,
                tenant_id=tenant_uuid,
                device_id=device_uuid,
                idempotency_key=request.headers.get("Idempotency-Key", ""),
                correlation_id=_correlation_id(request),
            )
        except DjangoValidationError as exc:
            detail = getattr(exc, "message_dict", None) or getattr(exc, "messages", None) or str(exc)
            raise ValidationError(detail) from exc
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        except ObjectDoesNotExist as exc:
            raise NotFound(str(exc) or "The assigned device is unavailable.") from exc
        response = Response(
            {
                "authorization_id": authorization.id,
                "enrollment_token": token,
                "expires_at": authorization.expires_at,
            },
            status=status.HTTP_201_CREATED,
        )
        response["Cache-Control"] = "no-store"
        response["Pragma"] = "no-cache"
        return response


class EnrollmentIntentStatusView(APIView):
    permission_classes = [IsAuthenticated, IsPlatformAdmin]

    @extend_schema(
        operation_id="device_enrollment_intent_status",
        responses=inline_serializer(
            name="DeviceEnrollmentIntentStatus",
            fields={
                "intent_id": serializers.UUIDField(),
                "device_id": serializers.UUIDField(),
                "status": serializers.CharField(),
                "attempts": serializers.IntegerField(),
                "csr_sha256": serializers.CharField(),
                "issuer_request_reference": serializers.UUIDField(),
                "issuer_reference": serializers.CharField(),
                "certificate_reference": serializers.CharField(),
                "certificate_serial_number": serializers.CharField(),
                "certificate_fingerprint": serializers.CharField(),
                "revocation_request_reference": serializers.UUIDField(),
                "revocation_submitted_at": serializers.DateTimeField(allow_null=True),
                "revocation_confirmed_at": serializers.DateTimeField(allow_null=True),
                "revocation_evidence_reference": serializers.CharField(),
                "bound_credential_id": serializers.UUIDField(allow_null=True),
                "last_error_code": serializers.CharField(),
                "recovery_reason_code": serializers.CharField(),
                "created_at": serializers.DateTimeField(),
                "issued_at": serializers.DateTimeField(allow_null=True),
            },
        ),
    )
    def get(self, request, tenant_id, intent_id):
        try:
            intent = get_issuance_intent(tenant_id=tenant_id, intent_id=intent_id)
        except DjangoValidationError as exc:
            detail = getattr(exc, "message_dict", None) or getattr(exc, "messages", None) or str(exc)
            raise ValidationError(detail) from exc
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        except ObjectDoesNotExist as exc:
            raise NotFound(str(exc) or "The issuance intent is unavailable.") from exc
        return Response(
            {
                "intent_id": intent.id,
                "device_id": intent.device_id,
                "status": intent.status,
                "attempts": intent.attempts,
                "csr_sha256": intent.csr_sha256,
                "issuer_request_reference": intent.issuer_request_reference,
                "issuer_reference": intent.issuer_reference,
                "certificate_reference": intent.certificate_reference,
                "certificate_serial_number": intent.certificate_serial_number,
                "certificate_fingerprint": intent.certificate_fingerprint,
                "revocation_request_reference": intent.revocation_request_reference,
                "revocation_submitted_at": intent.revocation_submitted_at,
                "revocation_confirmed_at": intent.revocation_confirmed_at,
                "revocation_evidence_reference": intent.revocation_evidence_reference,
                "bound_credential_id": intent.bound_credential_id,
                "last_error_code": intent.last_error_code,
                "recovery_reason_code": intent.recovery_reason_code,
                "created_at": intent.created_at,
                "issued_at": intent.issued_at,
            }
        )


class EnrollmentCertificateChainView(APIView):
    permission_classes = [IsAuthenticated, IsPlatformAdmin]

    @extend_schema(
        operation_id="device_enrollment_certificate_chain",
        responses=inline_serializer(
            name="DeviceEnrollmentCertificateChain",
            fields={
                "intent_id": serializers.UUIDField(),
                "device_id": serializers.UUIDField(),
                "certificate_pem": serializers.CharField(),
                "chain_pem": serializers.ListField(child=serializers.CharField()),
                "certificate_fingerprint": serializers.CharField(),
            },
        ),
    )
    def get(self, request, tenant_id, intent_id):
        try:
            material = get_issued_certificate_chain(tenant_id=tenant_id, intent_id=intent_id)
        except DjangoValidationError as exc:
            detail = getattr(exc, "message_dict", None) or getattr(exc, "messages", None) or str(exc)
            raise ValidationError(detail) from exc
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        except ObjectDoesNotExist as exc:
            raise NotFound(str(exc) or "The issued certificate is unavailable.") from exc
        response = Response(material)
        response["Cache-Control"] = "no-store"
        response["Pragma"] = "no-cache"
        return response


class DeviceEnrollmentCertificateView(APIView):
    """Token-scoped retrieval of public chain material for one submitted intent."""

    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(
        operation_id="device_enrollment_certificate_chain_by_token",
        request=EnrollmentTokenSerializer,
        responses={
            200: inline_serializer(
                name="DeviceEnrollmentCertificateChainByToken",
                fields={
                    "intent_id": serializers.UUIDField(),
                    "device_id": serializers.UUIDField(),
                    "certificate_pem": serializers.CharField(),
                    "chain_pem": serializers.ListField(child=serializers.CharField()),
                    "certificate_fingerprint": serializers.CharField(),
                },
            )
        },
    )
    def post(self, request, intent_id):
        serializer = EnrollmentTokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            material = get_submitted_certificate_chain(
                intent_id=intent_id,
                token=serializer.validated_data["enrollment_token"],
            )
        except DjangoValidationError as exc:
            detail = getattr(exc, "message_dict", None) or getattr(exc, "messages", None) or str(exc)
            raise ValidationError(detail) from exc
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        except ObjectDoesNotExist as exc:
            raise NotFound(str(exc) or "The issued certificate is unavailable.") from exc
        response = Response(material)
        response["Cache-Control"] = "no-store"
        response["Pragma"] = "no-cache"
        return response


class DeviceEnrollmentSubmissionView(APIView):
    """Unauthenticated device entry point; possession of the one-time token is required."""

    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(
        operation_id="device_enrollment_submit_csr",
        request=EnrollmentSubmissionSerializer,
        parameters=[_ENROLLMENT_IDEMPOTENCY_KEY],
        responses={
            202: inline_serializer(
                name="DeviceEnrollmentSubmissionResponse",
                fields={
                    "intent_id": serializers.UUIDField(),
                    "status": serializers.CharField(),
                    "csr_sha256": serializers.CharField(),
                },
            )
        },
    )
    def post(self, request):
        serializer = EnrollmentSubmissionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            intent, _created = submit_enrollment_csr(
                token=serializer.validated_data["enrollment_token"],
                idempotency_key=request.headers.get("Idempotency-Key", ""),
                csr_pem=serializer.validated_data["csr_pem"],
                correlation_id=_correlation_id(request),
            )
        except DjangoValidationError as exc:
            detail = getattr(exc, "message_dict", None) or getattr(exc, "messages", None) or str(exc)
            raise ValidationError(detail) from exc
        except DjangoPermissionDenied as exc:
            raise PermissionDenied(str(exc)) from exc
        except ObjectDoesNotExist as exc:
            raise NotFound(str(exc) or "Enrollment authorization is unavailable.") from exc
        return Response(
            {
                "intent_id": intent.id,
                "status": intent.status,
                "csr_sha256": intent.csr_sha256,
            },
            status=status.HTTP_202_ACCEPTED,
        )
