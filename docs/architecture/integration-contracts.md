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

Never trust tenant IDs or device IDs in a payload without checking them against authenticated principal and registry state.

## MQTT topic conventions

Initial topic shape:
`platform/{tenant_id}/devices/{device_id}/{message_type}`

Message types include telemetry, heartbeat, status, command, command acknowledgement, and configuration. Broker ACLs must bind a device credential to only its own tenant/device topics. Wildcard access should be denied unless explicitly required and reviewed.

## Delivery semantics

Assume at-least-once delivery and possible duplicate, delayed, or out-of-order messages. QoS does not create exactly-once business processing. Persist message identity and processing result to make consumers idempotent. Define retention and replay behavior.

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
