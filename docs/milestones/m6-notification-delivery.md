# M6 — Realtime, Notification Delivery, and Observability

## Outcome

SUPA can publish authorized, deduplicated realtime updates and push notifications from committed domain events, with enough observability to detect delivery delay, recipient leakage, and provider failures.

## Scope

- Transactional outbox consumer/worker for notification intents.
- Firebase Admin sender adapter with server-only credentials from secret management.
- Recipient resolution based on active tenant relationships and explicit permissions.
- Buyer notification preferences, quiet hours, channel selection, and unsubscribe controls.
- Delivery idempotency keyed by event, recipient, channel, and template version.
- Invalid/unregistered token deactivation and bounded retry with exponential backoff.
- Tenant-authorized WebSocket channels for active in-app updates.
- Metrics and structured logs for queue age, attempts, provider errors, invalid tokens, delivery outcomes, and notification-to-event correlation.

## Harvest availability event contract

The producer's harvest/stock application service remains authoritative. It commits the availability update and an outbox event in one transaction. Suggested event contracts are documented in `docs/architecture/business-connectivity.md`.

The notification worker must:
1. consume a versioned event and deduplicate it;
2. re-resolve current active buyer relationships for the producer tenant;
3. require the availability-notification permission and enabled preference;
4. generate minimal content and a safe resource reference;
5. send through FCM and record delivery state;
6. deactivate tokens rejected as unregistered and retry transient failures;
7. preserve a correlation chain from harvest event to recipient and provider result.

Push delivery is best-effort. It cannot reserve stock, change offer availability, or serve as the source of truth. The Android app fetches current offer details after notification open.

## Security requirements

- Firebase Admin credentials are never committed or included in Android build configuration.
- No global broadcast of tenant stock or buyer data.
- A notification is sent only to a buyer whose relationship is active at dispatch time.
- Do not include sensitive negotiated prices, personal data, or full order details on a lock screen.
- Revoked relationships and notification preferences take effect for subsequent dispatches.
- A notification ID is not an authorization credential.

## Exit criteria

- Outbox consumer is retry-safe and deduplicates repeated event delivery.
- Tests prove buyer relationship isolation across tenants and buyer accounts.
- Invalid tokens are deactivated; transient failures are retried with bounded backoff.
- Notification preferences and quiet hours are enforced.
- WebSocket and push recipient isolation tests pass.
- Dashboards and alerts show backlog age, delivery latency, and failure rates.

## Current boundary

M4 supplies Android FCM registration/receiving and the authenticated token registry API. This milestone adds server-side delivery. Real harvest availability notifications additionally depend on the M8 buyer relationship and offer publication contracts.
