from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpResponse
from django.test import RequestFactory
from rest_framework.test import APIClient

from platform_core.middleware import TenantContextMiddleware
from platform_core.models import (
    AuditEvent,
    EntitlementStatus,
    Membership,
    MembershipStatus,
    ModuleManifest,
    ModuleStatus,
    OutboxEvent,
    PlatformRole,
    Tenant,
    TenantRole,
    TenantStatus,
    User,
    UserPlatformRole,
)
from platform_core.services import mark_module_installed, set_module_entitlement
from platform_core.persistence import (
    begin_idempotent_operation,
    claim_pending_outbox_events,
    complete_idempotent_operation,
    enqueue_outbox_event,
    mark_outbox_event_published,
    receive_inbox_message,
    record_audit_event,
    retry_outbox_event,
)

@pytest.mark.django_db
def test_outbox_claim_is_leased_and_retry_uses_new_token(tenant):
    event = enqueue_outbox_event(event_type="inventory.changed", tenant=tenant, payload={"qty": 3})
    first_claim = claim_pending_outbox_events()
    assert len(first_claim) == 1
    first_token = first_claim[0].claim_token
    assert first_token is not None
    assert claim_pending_outbox_events() == []

    assert retry_outbox_event(
        event_id=event.pk, claim_token=first_token, error="temporary broker outage", delay=timedelta(0)
    )
    second_claim = claim_pending_outbox_events()
    assert len(second_claim) == 1
    second_token = second_claim[0].claim_token
    assert second_token != first_token
    assert mark_outbox_event_published(event_id=event.pk, claim_token=first_token) is False
    assert mark_outbox_event_published(event_id=event.pk, claim_token=second_token) is True
    assert claim_pending_outbox_events() == []



@pytest.fixture
def user(db):
    return User.objects.create_user(email="member@example.test", password="Strong-password-123")


@pytest.fixture
def tenant(db):
    return Tenant.objects.create(name="Tenant One", slug="tenant-one", status=TenantStatus.ACTIVE)


@pytest.fixture
def platform_admin(db):
    actor = User.objects.create_user(email="platform@example.test", password="Strong-password-123")
    UserPlatformRole.objects.create(user=actor, role=PlatformRole.PLATFORM_ADMIN)
    return actor


@pytest.mark.django_db
def test_user_can_have_memberships_in_multiple_tenants(user, tenant):
    second = Tenant.objects.create(name="Tenant Two", slug="tenant-two", status=TenantStatus.ACTIVE)
    Membership.objects.create(user=user, tenant=tenant, role=TenantRole.TENANT_ADMIN, status=MembershipStatus.ACTIVE)
    Membership.objects.create(user=user, tenant=second, role=TenantRole.MEMBER, status=MembershipStatus.ACTIVE)
    assert user.memberships.filter(status=MembershipStatus.ACTIVE).count() == 2


@pytest.mark.django_db
def test_tenant_selector_rejects_non_member(user, tenant):
    request = RequestFactory().get("/", HTTP_X_TENANT_SLUG=tenant.slug)
    request.user = user
    response = TenantContextMiddleware(lambda req: HttpResponse("ok"))(request)
    assert response.status_code == 403


@pytest.mark.django_db
def test_tenant_selector_accepts_active_member(user, tenant):
    Membership.objects.create(user=user, tenant=tenant, status=MembershipStatus.ACTIVE)
    request = RequestFactory().get("/", HTTP_X_TENANT_SLUG=tenant.slug)
    request.user = user
    response = TenantContextMiddleware(lambda req: HttpResponse(str(req.tenant.id)))(request)
    assert response.status_code == 200


@pytest.mark.django_db
def test_tenant_admin_cannot_grant_entitlement(user, tenant):
    module = ModuleManifest.objects.create(
        key="inventory", name="Inventory", version="1.0.0", status=ModuleStatus.INSTALLED
    )
    with pytest.raises(PermissionError):
        set_module_entitlement(tenant_id=tenant.id, module_key=module.key, enabled=True, actor=user)


@pytest.mark.django_db
def test_platform_admin_can_install_and_enable(platform_admin, tenant):
    module = ModuleManifest.objects.create(key="inventory", name="Inventory", version="1.0.0")
    mark_module_installed(module_key=module.key, actor=platform_admin)
    entitlement = set_module_entitlement(
        tenant_id=tenant.id, module_key=module.key, enabled=True, actor=platform_admin
    )
    assert ModuleManifest.objects.get(pk=module.pk).status == ModuleStatus.INSTALLED
    assert entitlement.status == EntitlementStatus.ENABLED


@pytest.mark.django_db
def test_uninstalled_module_cannot_be_enabled(platform_admin, tenant):
    ModuleManifest.objects.create(key="sales", name="Sales", version="1.0.0")
    with pytest.raises(ValidationError):
        set_module_entitlement(tenant_id=tenant.id, module_key="sales", enabled=True, actor=platform_admin)


@pytest.mark.django_db
def test_tenant_modules_api_requires_context(user):
    client = APIClient()
    client.force_authenticate(user)
    response = client.get("/api/v1/tenant/modules/")
    assert response.status_code == 403
    assert response.data["error"]["code"] == "permission_denied"


@pytest.mark.django_db
def test_tenant_admin_cannot_access_platform_api(user):
    client = APIClient()
    client.force_authenticate(user)
    assert client.get("/api/v1/platform/tenants/").status_code == 403


@pytest.mark.django_db
def test_tenant_list_api_uses_standard_pagination(user, tenant):
    second = Tenant.objects.create(name="Tenant Two", slug="tenant-two", status=TenantStatus.ACTIVE)
    Membership.objects.create(user=user, tenant=tenant, status=MembershipStatus.ACTIVE)
    Membership.objects.create(user=user, tenant=second, status=MembershipStatus.ACTIVE)
    client = APIClient()
    client.force_authenticate(user)
    response = client.get("/api/v1/tenants/?page_size=1")
    assert response.status_code == 200
    assert response.data["count"] == 2
    assert len(response.data["results"]) == 1


@pytest.mark.django_db
def test_audit_and_outbox_share_business_transaction(tenant, user):
    with pytest.raises(RuntimeError):
        with transaction.atomic():
            record_audit_event(action="inventory.adjusted", actor=user, tenant=tenant)
            enqueue_outbox_event(event_type="inventory.adjusted", tenant=tenant, payload={"delta": 4})
            raise RuntimeError("simulate transaction rollback")

    assert AuditEvent.objects.count() == 0
    assert OutboxEvent.objects.count() == 0


@pytest.mark.django_db
def test_inbox_deduplicates_repeated_delivery(tenant):
    first, created_first = receive_inbox_message(
        source="warehouse-adapter", message_id="evt-001", tenant=tenant, payload={"qty": 10}
    )
    second, created_second = receive_inbox_message(
        source="warehouse-adapter", message_id="evt-001", tenant=tenant, payload={"qty": 999}
    )
    assert created_first is True
    assert created_second is False
    assert first.pk == second.pk
    assert second.payload == {"qty": 10}


@pytest.mark.django_db
def test_idempotency_replays_same_payload_and_rejects_key_reuse(tenant):
    record, created = begin_idempotent_operation(tenant=tenant, key="request-001", payload={"qty": 5})
    assert created is True
    complete_idempotent_operation(record=record, response_status=201, response_body={"id": "result-1"})

    replay, replay_created = begin_idempotent_operation(
        tenant=tenant, key="request-001", payload={"qty": 5}
    )
    assert replay_created is False
    assert replay.response_status == 201
    assert replay.response_body == {"id": "result-1"}

    with pytest.raises(ValidationError):
        begin_idempotent_operation(tenant=tenant, key="request-001", payload={"qty": 6})


@pytest.mark.django_db
def test_openapi_schema_and_swagger_docs_are_available(user):
    client = APIClient()
    client.force_authenticate(user)
    schema = client.get("/api/schema/")
    docs = client.get("/api/docs/")
    assert schema.status_code == 200
    assert "openapi" in schema.data
    assert docs.status_code == 200


@pytest.mark.django_db
def test_domain_model_packages_preserve_legacy_app_label_and_manager_path():
    from django.apps import apps
    from platform_core.models import ExternalIdentity, PushDevice, UserManager
    from platform_core.models.audit import AuditEvent as DomainAuditEvent
    from platform_core.models.events import OutboxEvent as DomainOutboxEvent
    from platform_core.models.identity import User as DomainUser
    from platform_core.models.iam import Membership as DomainMembership
    from platform_core.models.modules import ModuleManifest as DomainModuleManifest
    from platform_core.models.tenants import Tenant as DomainTenant

    models = (
        DomainUser, DomainTenant, DomainMembership, DomainModuleManifest,
        DomainAuditEvent, DomainOutboxEvent, ExternalIdentity, PushDevice,
    )
    assert all(model._meta.app_label == "platform_core" for model in models)
    assert apps.get_model("platform_core", "User") is DomainUser
    assert UserManager.__module__ == "platform_core.models"
