from django.urls import path

from .api import (
    DeviceAssignmentHistoryView,
    DeviceAssignmentReleaseView,
    DeviceCapabilityListView,
    DeviceCapabilityUpdateView,
    DeviceCredentialActivateView,
    DeviceCredentialListCreateView,
    DeviceCredentialRevokeView,
    DeviceDetailView,
    DeviceLifecycleActionView,
    DeviceListCreateView,
    PlatformDeviceRegistryListView,
    PlatformDeviceReassignmentView,
    PlatformTenantDeviceListCreateView,
)
from .enrollment_api import (
    DeviceEnrollmentCertificateView,
    DeviceEnrollmentSubmissionView,
    EnrollmentAuthorizationView,
    EnrollmentCertificateChainView,
    EnrollmentIntentStatusView,
)

urlpatterns = [
    path("device-enrollment/submissions/", DeviceEnrollmentSubmissionView.as_view(), name="device-enrollment-submit"),
    path(
        "device-enrollment/submissions/<uuid:intent_id>/certificate-chain/",
        DeviceEnrollmentCertificateView.as_view(),
        name="device-enrollment-certificate-chain-by-token",
    ),
    path(
        "platform/tenants/<uuid:tenant_id>/device-issuance-intents/<uuid:intent_id>/",
        EnrollmentIntentStatusView.as_view(),
        name="device-enrollment-intent-status",
    ),
    path(
        "platform/tenants/<uuid:tenant_id>/device-issuance-intents/<uuid:intent_id>/certificate-chain/",
        EnrollmentCertificateChainView.as_view(),
        name="device-enrollment-certificate-chain",
    ),
    path(
        "platform/tenants/<uuid:tenant_id>/devices/<uuid:device_id>/enrollment-authorizations/",
        EnrollmentAuthorizationView.as_view(),
        name="device-enrollment-authorization-create",
    ),
    path("devices/", DeviceListCreateView.as_view(), name="device-list-create"),
    path("devices/<uuid:device_id>/", DeviceDetailView.as_view(), name="device-detail"),
    path(
        "devices/<uuid:device_id>/lifecycle/<str:action>/",
        DeviceLifecycleActionView.as_view(),
        name="device-lifecycle-action",
    ),
    path(
        "devices/<uuid:device_id>/assignments/",
        DeviceAssignmentHistoryView.as_view(),
        name="device-assignment-history",
    ),
    path(
        "devices/<uuid:device_id>/assignments/release/",
        DeviceAssignmentReleaseView.as_view(),
        name="device-assignment-release",
    ),
    path(
        "devices/<uuid:device_id>/credentials/",
        DeviceCredentialListCreateView.as_view(),
        name="device-credential-list-create",
    ),
    path(
        "devices/<uuid:device_id>/credentials/<uuid:credential_id>/activate/",
        DeviceCredentialActivateView.as_view(),
        name="device-credential-activate",
    ),
    path(
        "devices/<uuid:device_id>/credentials/<uuid:credential_id>/revoke/",
        DeviceCredentialRevokeView.as_view(),
        name="device-credential-revoke",
    ),
    path(
        "devices/<uuid:device_id>/capabilities/",
        DeviceCapabilityListView.as_view(),
        name="device-capability-list",
    ),
    path(
        "devices/<uuid:device_id>/capabilities/<str:capability_code>/",
        DeviceCapabilityUpdateView.as_view(),
        name="device-capability-update",
    ),
    path("platform/devices/", PlatformDeviceRegistryListView.as_view(), name="platform-device-registry-list"),
    path(
        "platform/tenants/<uuid:tenant_id>/devices/",
        PlatformTenantDeviceListCreateView.as_view(),
        name="platform-tenant-device-list-create",
    ),
    path(
        "platform/devices/<uuid:device_id>/reassign/",
        PlatformDeviceReassignmentView.as_view(),
        name="platform-device-reassign",
    ),
]
