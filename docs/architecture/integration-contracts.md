# Integration and Device Contracts

## Common message envelope

All asynchronous contracts should define, where applicable:
- schema/event name and version;
- unique message/event ID;
- occurred-at timestamp in UTC and source timezone/offset where meaningful;
- tenant ID and device/service identity;
- correlation and causation IDs;
- producer identity;
- payload schema and validation rules;
- idempotency/deduplication key;
- freshness/expiry semantics.

Never trust tenant IDs or device IDs in a payload without checking them against authenticated principal and registry state. The M5.1 registry resolves the authenticated device certificate to its current tenant assignment; see [Device Registry](device-registry.md).

## M2 persistence primitives

- **Audit event:** append-only record of actor, tenant, action, resource reference, metadata, timestamp, request IP/user-agent where available, and correlation ID. PostgreSQL rejects UPDATE and DELETE.
- **Idempotency record:** tenant-scoped key plus canonical request hash and stored response. Repeating the same key and payload reuses the original result; reusing the key with a different payload is a validation conflict. Expired keys may be claimed again.
- **Transactional outbox:** event rows are inserted in the same database transaction as the business change. A worker later claims due rows using row locks with `SKIP LOCKED`; publication and retry policy are worker responsibilities.
- **Inbox:** inbound message identity is unique by source and message ID. Duplicate delivery returns the already persisted message instead of creating a second effect.

Delivery is at least once. The outbox/inbox pattern does not claim exactly-once transport. Consumers must make state changes idempotent and preserve correlation/causation metadata.

## API conventions

- API version prefix: `/api/v1/`.
- Errors use `{"error":{"code":"...","detail":"...","fields":null}}`; validation errors populate `fields`.
- List responses use page-number pagination with `count`, `next`, `previous`, and `results`. Default page size is 50; clients may request up to 200.
- OpenAPI schema: `/api/schema/`.
- Swagger UI: `/api/docs/`.
- Tenant context remains a selector only. The server validates membership and binds the database context before tenant-scoped queries.

## MQTT topic conventions

Initial topic shape:
`platform/{tenant_id}/devices/{device_id}/{message_type}`

Message types include telemetry, heartbeat, status, command, command acknowledgement, and configuration. Broker ACLs must bind a device credential to only its own tenant/device topics. Wildcard access should be denied unless explicitly required and reviewed.

## Telemetry

Telemetry schemas should include measurement name, value, unit, observed timestamp, received timestamp, quality/status, and calibration/device metadata when applicable. Preserve raw input when needed for diagnostics, with retention limits. Separate current/latest state from historical measurements and aggregates.

## Commands and actuators

A command should include command ID, tenant/device target, requested action, issued-at time, expiry, actor, authorization context, and correlation ID. Device acknowledgement should identify accepted/rejected/expired status. Report actual resulting state separately from command receipt.

Never infer that a command succeeded merely because it was published or acknowledged. Validate physical state when the device can report it. Implement rate limits, safety interlocks, command allowlists, and local failsafes. Cloud loss must not leave an actuator in an unsafe state.

## Attendance adapter contract

A vendor adapter translates device-specific records into a normalized event containing:
- source vendor/model and device ID;
- tenant ID resolved through registered device assignment;
- vendor event ID or stable deduplication key;
- employee enrollment identifier (not assumed globally unique);
- event timestamp and timezone/offset;
- event type/direction if supported;
- received-at timestamp;
- raw payload reference and adapter version.

Preserve the raw event separately from the normalized event. Resolve employee mapping only within the tenant. Handle clock drift, duplicate downloads, device resets, and delayed synchronization. Do not assume all terminals have the same event semantics.

## Gateway requirements

A local gateway may bridge LAN-only terminals or proprietary SDKs. It must have its own registered identity, encrypted credentials, least-privilege tenant/device assignment, durable retry queue, health reporting, and safe upgrade procedure. It must not become an unrestricted tunnel into tenant networks.

## Realtime delivery

WebSocket authorization is evaluated at connection and subscription time, with tenant membership/entitlement checks. Revalidate or disconnect on membership suspension or entitlement revocation. Never broadcast a tenant event to a global room.

## Contract evolution

Use additive, backward-compatible changes where possible. Consumers must reject unsupported major versions safely and report dead-letter/reconciliation needs. Document deprecation windows and compatibility tests.
