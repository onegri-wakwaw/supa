"""Compatibility facade for audit, event, and idempotency persistence."""
from .audit.persistence import record_audit_event
from .events.persistence import (
    begin_idempotent_operation,
    canonical_request_hash,
    claim_pending_outbox_events,
    complete_idempotent_operation,
    enqueue_outbox_event,
    mark_outbox_event_published,
    receive_inbox_message,
    retry_outbox_event,
)

__all__ = [
    "record_audit_event",
    "canonical_request_hash",
    "enqueue_outbox_event",
    "receive_inbox_message",
    "begin_idempotent_operation",
    "complete_idempotent_operation",
    "claim_pending_outbox_events",
    "mark_outbox_event_published",
    "retry_outbox_event",
]
