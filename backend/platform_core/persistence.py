import hashlib
import json
import uuid
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from .models import (
    AuditEvent,
    IdempotencyRecord,
    IdempotencyState,
    InboxMessage,
    OutboxEvent,
)


def canonical_request_hash(payload):
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


@transaction.atomic
def record_audit_event(
    *, action, actor=None, tenant, resource_type="", resource_id="", metadata=None,
    correlation_id=None, ip_address=None, user_agent=""
):
    """Append a tenant-scoped security/business audit event in the caller's transaction."""
    if tenant is None:
        raise ValidationError("Audit events must be assigned to a tenant.")
    return AuditEvent.objects.create(
        action=action,
        actor=actor,
        tenant=tenant,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id else "",
        metadata=metadata or {},
        correlation_id=correlation_id,
        ip_address=ip_address,
        user_agent=user_agent or "",
    )


@transaction.atomic
def enqueue_outbox_event(*, event_type, payload, tenant, schema_version=1, correlation_id=None):
    """Persist a tenant event atomically with the business transaction."""
    if tenant is None:
        raise ValidationError("Outbox events must be assigned to a tenant.")
    return OutboxEvent.objects.create(
        event_type=event_type,
        payload=payload,
        tenant=tenant,
        schema_version=schema_version,
        correlation_id=correlation_id,
    )


@transaction.atomic
def receive_inbox_message(*, source, message_id, payload, tenant):
    """Persist an inbound message once within its tenant; duplicates return the existing row."""
    if tenant is None:
        raise ValidationError("Inbox messages must be assigned to a tenant.")
    message, created = InboxMessage.objects.get_or_create(
        source=source,
        message_id=str(message_id),
        defaults={"payload": payload, "tenant": tenant},
    )
    return message, created


@transaction.atomic
def begin_idempotent_operation(*, tenant, key, payload, ttl=timedelta(hours=24)):
    """Claim a tenant-scoped idempotency key and detect key reuse with different input."""
    if not key or len(key) > 160:
        raise ValidationError("A non-empty Idempotency-Key of at most 160 characters is required.")
    request_hash = canonical_request_hash(payload)
    try:
        with transaction.atomic():
            record = IdempotencyRecord.objects.create(
                tenant=tenant,
                key=key,
                request_hash=request_hash,
                expires_at=timezone.now() + ttl,
            )
        return record, True
    except IntegrityError:
        record = IdempotencyRecord.objects.select_for_update().get(tenant=tenant, key=key)
        if record.expires_at <= timezone.now():
            record.request_hash = request_hash
            record.state = IdempotencyState.PROCESSING
            record.response_status = None
            record.response_body = None
            record.expires_at = timezone.now() + ttl
            record.save(
                update_fields=("request_hash", "state", "response_status", "response_body", "expires_at")
            )
            return record, True
        if record.request_hash != request_hash:
            raise ValidationError(
                "Idempotency-Key was already used with a different request payload."
            ) from None
        return record, False


@transaction.atomic
def complete_idempotent_operation(*, record, response_status, response_body):
    record.state = IdempotencyState.COMPLETED
    record.response_status = response_status
    record.response_body = response_body
    record.save(update_fields=("state", "response_status", "response_body"))
    return record


@transaction.atomic
def claim_pending_outbox_events(*, limit=100, lease=timedelta(minutes=2)):
    """Lease due events to one worker; expired leases are eligible for retry."""
    now = timezone.now()
    events = list(
        OutboxEvent.objects.select_for_update(skip_locked=True)
        .filter(published_at__isnull=True, available_at__lte=now)
        .filter(Q(claimed_until__isnull=True) | Q(claimed_until__lte=now))
        .order_by("occurred_at")[:limit]
    )
    for event in events:
        event.attempts += 1
        event.claim_token = uuid.uuid4()
        event.claimed_until = now + lease
        event.save(update_fields=("attempts", "claim_token", "claimed_until"))
    return events


@transaction.atomic
def mark_outbox_event_published(*, event_id, claim_token):
    updated = OutboxEvent.objects.filter(pk=event_id, claim_token=claim_token).update(
        published_at=timezone.now(), claim_token=None, claimed_until=None
    )
    return updated == 1


@transaction.atomic
def retry_outbox_event(*, event_id, claim_token, error, delay=timedelta(seconds=30)):
    updated = OutboxEvent.objects.filter(pk=event_id, claim_token=claim_token).update(
        available_at=timezone.now() + delay,
        last_error=str(error)[:10000],
        claim_token=None,
        claimed_until=None,
    )
    return updated == 1
