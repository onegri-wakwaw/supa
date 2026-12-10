import os
from pathlib import Path
from uuid import UUID

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.exceptions import APIException, NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from ..events.persistence import begin_idempotent_operation, complete_idempotent_operation
from ..iam.permissions import IsPlatformAdmin
from ..models import (
    Device,
    DeviceAssignment,
    DeviceAssignmentStatus,
    DeviceCapability,
    DeviceCredential,
    Tenant,
    TenantStatus,
)
from ..pagination import DefaultPageNumberPagination
from ..tenants.services import tenant_database_scope
from .activation import activate_issued_device_credential
from .credentials import attach_device_credential, revoke_device_credential
from .permissions import CanManageTenantDevices
from .serializers import (
    DeviceAssignmentSerializer,
    DeviceCapabilitySerializer,
    DeviceCapabilityUpdateSerializer,
    DeviceCredentialActivateSerializer,
    DeviceCredentialAttachSerializer,
    DeviceCredentialSerializer,
    DeviceMetadataUpdateSerializer,
    DeviceRegistrationSerializer,
    DeviceReassignmentSerializer,
    DeviceSerializer,
    PlatformDeviceRegistrySerializer,
)
from .step_ca import StepCaTrustVerifier
from .services import (
    get_assigned_device,
    list_assigned_devices,
    register_device,
    release_device_assignment,
    reassign_device,
    transition_device_lifecycle,
    device_row_scope,
    update_device_metadata,
    upsert_device_capability,
)


_IDEMPOTENCY_HEADER = OpenApiParameter(
    name="Idempotency-Key",
    type=OpenApiTypes.STR,
    location=OpenApiParameter.HEADER,
    required=True,
    description="Required to safely replay this write operation.",
)
_PAGE_PARAMETERS = [
    OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
    OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
]


def _paginated_schema(name, item_serializer):
    return inline_serializer(
        name=name,
        fields={
            "count": serializers.IntegerField(),
            "next": serializers.URLField(allow_null=True),
            "previous": serializers.URLField(allow_null=True),
            "results": item_serializer(many=True),
        },
    )


class IdempotencyConflict(APIException):
    status_code = 409
    default_detail = "An operation with this idempotency key is still processing."
    default_code = "idempotency_conflict"


class ActivationTrustRootUnavailable(APIException):
    status_code = 503
    default_detail = "The pinned certificate trust root is not configured."
    default_code = "activation_trust_root_unavailable"


def _correlation_id(request):
    value = request.headers.get("X-Correlation-ID")
    if not value:
        return None
    try:
        return UUID(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError({"correlation_id": "Must be a UUID."}) from exc


def _safe_service_call(callback):
    try:
        return callback()
    except DjangoValidationError as exc:
        detail = getattr(exc, "message_dict", None) or getattr(exc, "messages", None) or str(exc)
        raise ValidationError(detail) from exc
    except DjangoPermissionDenied as exc:
        raise PermissionDenied(str(exc)) from exc
    except ObjectDoesNotExist as exc:
        raise NotFound(str(exc) or "The requested registry resource was not found.") from exc


@transaction.atomic
def _idempotent_response(*, request, tenant, payload, callback, response_status):
    key = request.headers.get("Idempotency-Key", "").strip()
    if not key:
        raise ValidationError({"idempotency_key": "The Idempotency-Key header is required for this operation."})
    try:
        record, created = begin_idempotent_operation(tenant=tenant, key=key, payload=payload)
    except DjangoValidationError as exc:
        detail = getattr(exc, "message_dict", None) or getattr(exc, "messages", None) or str(exc)
        raise ValidationError(detail) from exc
    if not created:
        if record.response_status is None:
            raise IdempotencyConflict()
        return Response(record.response_body, status=record.response_status)

    result = _safe_service_call(callback)
    complete_idempotent_operation(
        record=record,
        response_status=response_status,
        response_body=result,
    )
    return Response(result, status=response_status)


def _write_payload(request, **path_values):
    return {"method": request.method, "path": request.path, "path_values": path_values, "body": request.data}


def _tenant_device_queryset(*, tenant):
    return list_assigned_devices(tenant=tenant)


def _paginated_response(request, view, queryset, serializer_class):
    paginator = DefaultPageNumberPagination()
    page = paginator.paginate_queryset(queryset, request, view=view)
    return paginator.get_paginated_response(serializer_class(page, many=True).data)


def _target_tenant(tenant_id):
    try:
        tenant = Tenant.objects.get(pk=tenant_id)
    except Tenant.DoesNotExist as exc:
        raise NotFound("Tenant does not exist.") from exc
    if tenant.status != TenantStatus.ACTIVE:
        raise ValidationError("Devices can only be managed for active tenants.")
    return tenant


class DeviceListCreateView(APIView):
    permission_classes = [IsAuthenticated, CanManageTenantDevices]

    @extend_schema(
        operation_id="devices_list",
        parameters=_PAGE_PARAMETERS,
        responses=_paginated_schema("DevicePage", DeviceSerializer),
    )
    def get(self, request):
        with tenant_database_scope(request.tenant.id):
            devices = list(_tenant_device_queryset(tenant=request.tenant))
        return _paginated_response(request, self, devices, DeviceSerializer)

    @extend_schema(
        operation_id="devices_register",
        request=DeviceRegistrationSerializer,
        responses={201: DeviceSerializer},
        parameters=[_IDEMPOTENCY_HEADER],
    )
    def post(self, request):
        serializer = DeviceRegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        tenant = request.tenant
        return _idempotent_response(
            request=request,
            tenant=tenant,
            payload=_write_payload(request),
            callback=lambda: DeviceSerializer(
                register_device(
                    actor=request.user,
                    tenant=tenant,
                    **values,
                    correlation_id=_correlation_id(request),
                )
            ).data,
            response_status=status.HTTP_201_CREATED,
        )


class DeviceDetailView(APIView):
    permission_classes = [IsAuthenticated, CanManageTenantDevices]

    @extend_schema(operation_id="devices_retrieve", responses=DeviceSerializer)
    def get(self, request, device_id):
        with tenant_database_scope(request.tenant.id):
            device = _safe_service_call(
                lambda: get_assigned_device(device_id=device_id, tenant=request.tenant)
            )
            return Response(DeviceSerializer(device).data)

    @extend_schema(
        operation_id="devices_update_metadata",
        request=DeviceMetadataUpdateSerializer,
        responses=DeviceSerializer,
        parameters=[_IDEMPOTENCY_HEADER],
    )
    def patch(self, request, device_id):
        serializer = DeviceMetadataUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        tenant = request.tenant
        return _idempotent_response(
            request=request,
            tenant=tenant,
            payload=_write_payload(request, device_id=str(device_id)),
            callback=lambda: DeviceSerializer(
                update_device_metadata(
                    actor=request.user,
                    tenant=tenant,
                    device_id=device_id,
                    changes=serializer.validated_data,
                    correlation_id=_correlation_id(request),
                )
            ).data,
            response_status=status.HTTP_200_OK,
        )


class DeviceLifecycleActionView(APIView):
    permission_classes = [IsAuthenticated, CanManageTenantDevices]

    ACTION_STATUSES = {
        "provisioning": "provisioning",
        "suspend": "suspended",
        "reactivate": "active",
        "revoke": "revoked",
        "retire": "retired",
    }

    @extend_schema(
        operation_id="devices_lifecycle_action",
        request=None,
        responses=DeviceSerializer,
        parameters=[_IDEMPOTENCY_HEADER],
    )
    def post(self, request, device_id, action):
        target_status = self.ACTION_STATUSES.get(action)
        if target_status is None:
            raise NotFound("Unsupported device lifecycle action.")
        tenant = request.tenant
        return _idempotent_response(
            request=request,
            tenant=tenant,
            payload=_write_payload(request, device_id=str(device_id), action=action),
            callback=lambda: DeviceSerializer(
                transition_device_lifecycle(
                    actor=request.user,
                    tenant=tenant,
                    device_id=device_id,
                    target_status=target_status,
                    correlation_id=_correlation_id(request),
                )
            ).data,
            response_status=status.HTTP_200_OK,
        )


class DeviceAssignmentHistoryView(APIView):
    permission_classes = [IsAuthenticated, CanManageTenantDevices]

    @extend_schema(
        operation_id="device_assignment_history",
        parameters=_PAGE_PARAMETERS,
        responses=_paginated_schema("DeviceAssignmentPage", DeviceAssignmentSerializer),
    )
    def get(self, request, device_id):
        with tenant_database_scope(request.tenant.id):
            assignments = DeviceAssignment.objects.filter(
                device_id=device_id,
                tenant=request.tenant,
            ).order_by("-assigned_at")
            if not assignments.exists():
                raise NotFound("The device has no assignment history for this tenant.")
            return _paginated_response(request, self, assignments, DeviceAssignmentSerializer)


class DeviceAssignmentReleaseView(APIView):
    permission_classes = [IsAuthenticated, CanManageTenantDevices]

    @extend_schema(
        operation_id="device_assignment_release",
        request=None,
        responses=DeviceAssignmentSerializer,
        parameters=[_IDEMPOTENCY_HEADER],
    )
    def post(self, request, device_id):
        tenant = request.tenant
        return _idempotent_response(
            request=request,
            tenant=tenant,
            payload=_write_payload(request, device_id=str(device_id)),
            callback=lambda: DeviceAssignmentSerializer(
                release_device_assignment(
                    actor=request.user,
                    tenant=tenant,
                    device_id=device_id,
                    correlation_id=_correlation_id(request),
                )
            ).data,
            response_status=status.HTTP_200_OK,
        )


class DeviceCredentialListCreateView(APIView):
    permission_classes = [IsAuthenticated, CanManageTenantDevices]

    @extend_schema(
        operation_id="device_credentials_list",
        parameters=_PAGE_PARAMETERS,
        responses=_paginated_schema("DeviceCredentialPage", DeviceCredentialSerializer),
    )
    def get(self, request, device_id):
        with tenant_database_scope(request.tenant.id):
            _safe_service_call(lambda: get_assigned_device(device_id=device_id, tenant=request.tenant))
            credentials = DeviceCredential.objects.filter(device_id=device_id).order_by("-created_at")
            return _paginated_response(request, self, credentials, DeviceCredentialSerializer)

    @extend_schema(
        operation_id="device_credentials_attach",
        request=DeviceCredentialAttachSerializer,
        responses={201: DeviceCredentialSerializer},
        parameters=[_IDEMPOTENCY_HEADER],
    )
    def post(self, request, device_id):
        serializer = DeviceCredentialAttachSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tenant = request.tenant
        return _idempotent_response(
            request=request,
            tenant=tenant,
            payload=_write_payload(request, device_id=str(device_id)),
            callback=lambda: DeviceCredentialSerializer(
                attach_device_credential(
                    actor=request.user,
                    tenant=tenant,
                    device_id=device_id,
                    **serializer.validated_data,
                    correlation_id=_correlation_id(request),
                )
            ).data,
            response_status=status.HTTP_201_CREATED,
        )


class DeviceCredentialRevokeView(APIView):
    permission_classes = [IsAuthenticated, CanManageTenantDevices]

    @extend_schema(
        operation_id="device_credentials_revoke",
        request=None,
        responses=DeviceCredentialSerializer,
        parameters=[_IDEMPOTENCY_HEADER],
    )
    def post(self, request, device_id, credential_id):
        tenant = request.tenant
        return _idempotent_response(
            request=request,
            tenant=tenant,
            payload=_write_payload(
                request, device_id=str(device_id), credential_id=str(credential_id)
            ),
            callback=lambda: DeviceCredentialSerializer(
                revoke_device_credential(
                    actor=request.user,
                    tenant=tenant,
                    device_id=device_id,
                    credential_id=credential_id,
                    correlation_id=_correlation_id(request),
                )
            ).data,
            response_status=status.HTTP_200_OK,
        )


class DeviceCredentialActivateView(APIView):
    permission_classes = [IsAuthenticated, CanManageTenantDevices]

    @extend_schema(
        operation_id="device_credentials_activate",
        request=DeviceCredentialActivateSerializer,
        responses=DeviceCredentialSerializer,
        parameters=[_IDEMPOTENCY_HEADER],
    )
    def post(self, request, device_id, credential_id):
        serializer = DeviceCredentialActivateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        root_path = Path(os.environ.get("SUPA_STEP_CA_ROOT_CERTIFICATE", ""))
        if not root_path.is_file():
            raise ActivationTrustRootUnavailable()
        verifier = StepCaTrustVerifier(root_path)
        tenant = request.tenant
        return _idempotent_response(
            request=request,
            tenant=tenant,
            payload=_write_payload(
                request,
                device_id=str(device_id),
                credential_id=str(credential_id),
                intent_id=str(serializer.validated_data["intent_id"]),
            ),
            callback=lambda: DeviceCredentialSerializer(
                activate_issued_device_credential(
                    credential_id=credential_id,
                    tenant=tenant,
                    intent_id=serializer.validated_data["intent_id"],
                    verifier=verifier,
                    actor=request.user,
                    correlation_id=_correlation_id(request),
                    device_id=device_id,
                )
            ).data,
            response_status=status.HTTP_200_OK,
        )


class DeviceCapabilityListView(APIView):
    permission_classes = [IsAuthenticated, CanManageTenantDevices]

    @extend_schema(
        operation_id="device_capabilities_list",
        parameters=_PAGE_PARAMETERS,
        responses=_paginated_schema("DeviceCapabilityPage", DeviceCapabilitySerializer),
    )
    def get(self, request, device_id):
        with tenant_database_scope(request.tenant.id):
            _safe_service_call(lambda: get_assigned_device(device_id=device_id, tenant=request.tenant))
            capabilities = DeviceCapability.objects.filter(device_id=device_id).order_by("capability_code")
            return _paginated_response(request, self, capabilities, DeviceCapabilitySerializer)


class DeviceCapabilityUpdateView(APIView):
    permission_classes = [IsAuthenticated, CanManageTenantDevices]

    @extend_schema(
        operation_id="device_capability_update",
        request=DeviceCapabilityUpdateSerializer,
        responses=DeviceCapabilitySerializer,
        parameters=[_IDEMPOTENCY_HEADER],
    )
    def put(self, request, device_id, capability_code):
        serializer = DeviceCapabilityUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tenant = request.tenant
        return _idempotent_response(
            request=request,
            tenant=tenant,
            payload=_write_payload(
                request, device_id=str(device_id), capability_code=capability_code
            ),
            callback=lambda: DeviceCapabilitySerializer(
                upsert_device_capability(
                    actor=request.user,
                    tenant=tenant,
                    device_id=device_id,
                    capability_code=capability_code,
                    **serializer.validated_data,
                    correlation_id=_correlation_id(request),
                )
            ).data,
            response_status=status.HTTP_200_OK,
        )


class PlatformDeviceRegistryListView(APIView):
    permission_classes = [IsPlatformAdmin]

    @extend_schema(
        operation_id="platform_devices_list",
        parameters=_PAGE_PARAMETERS,
        responses=_paginated_schema("PlatformDeviceRegistryPage", PlatformDeviceRegistrySerializer),
    )
    def get(self, request):
        latest_assignments = {}
        for tenant in Tenant.objects.order_by("id"):
            with tenant_database_scope(tenant.id):
                assignments = DeviceAssignment.objects.filter(tenant=tenant).values(
                    "device_id", "tenant_id", "status", "assigned_at"
                )
                for assignment in assignments:
                    previous = latest_assignments.get(assignment["device_id"])
                    if previous is None or assignment["assigned_at"] > previous["assigned_at"]:
                        latest_assignments[assignment["device_id"]] = assignment

        records = []
        for device_id, assignment in latest_assignments.items():
            with device_row_scope(device_id):
                device = _safe_service_call(lambda device_id=device_id: Device.objects.get(pk=device_id))
                record = dict(DeviceSerializer(device).data)
            record["tenant_id"] = (
                str(assignment["tenant_id"])
                if assignment["status"] == DeviceAssignmentStatus.ACTIVE
                else None
            )
            record["last_assigned_tenant_id"] = str(assignment["tenant_id"])
            record["assignment_status"] = assignment["status"]
            records.append(record)
        records.sort(key=lambda device: device["device_identifier"])
        paginator = DefaultPageNumberPagination()
        page = paginator.paginate_queryset(records, request, view=self)
        return paginator.get_paginated_response(page)


class PlatformTenantDeviceListCreateView(APIView):
    permission_classes = [IsPlatformAdmin]

    @extend_schema(
        operation_id="platform_tenant_devices_list",
        parameters=_PAGE_PARAMETERS,
        responses=_paginated_schema("PlatformTenantDevicePage", DeviceSerializer),
    )
    def get(self, request, tenant_id):
        tenant = _target_tenant(tenant_id)
        with tenant_database_scope(tenant.id):
            devices = list(_tenant_device_queryset(tenant=tenant))
        return _paginated_response(request, self, devices, DeviceSerializer)

    @extend_schema(
        operation_id="platform_tenant_devices_register",
        request=DeviceRegistrationSerializer,
        responses={201: DeviceSerializer},
        parameters=[_IDEMPOTENCY_HEADER],
    )
    def post(self, request, tenant_id):
        tenant = _target_tenant(tenant_id)
        serializer = DeviceRegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        with tenant_database_scope(tenant.id):
            return _idempotent_response(
                request=request,
                tenant=tenant,
                payload=_write_payload(request, tenant_id=str(tenant.id)),
                callback=lambda: DeviceSerializer(
                    register_device(
                        actor=request.user,
                        tenant=tenant,
                        **values,
                        correlation_id=_correlation_id(request),
                    )
                ).data,
                response_status=status.HTTP_201_CREATED,
            )


class PlatformDeviceReassignmentView(APIView):
    permission_classes = [IsPlatformAdmin]

    @extend_schema(
        operation_id="platform_device_reassign",
        request=DeviceReassignmentSerializer,
        responses={201: DeviceAssignmentSerializer},
        parameters=[_IDEMPOTENCY_HEADER],
    )
    def post(self, request, device_id):
        serializer = DeviceReassignmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        tenant = _target_tenant(values["new_tenant_id"])
        with tenant_database_scope(tenant.id):
            return _idempotent_response(
                request=request,
                tenant=tenant,
                payload=_write_payload(request, device_id=str(device_id)),
                callback=lambda: DeviceAssignmentSerializer(
                    reassign_device(
                        actor=request.user,
                        device_id=device_id,
                        **values,
                        correlation_id=_correlation_id(request),
                    )
                ).data,
                response_status=status.HTTP_201_CREATED,
            )
