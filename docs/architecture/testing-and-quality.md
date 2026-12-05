# Testing and Quality Strategy

## Testing pyramid

1. **Unit tests:** pure domain rules, permission evaluation, manifest validation, mapping, and serialization.
2. **Component tests:** module application services and repositories with controlled dependencies.
3. **Integration tests:** PostgreSQL constraints/RLS, transaction boundaries, outbox/inbox, MQTT broker, and adapter contracts.
4. **API/client tests:** REST authorization, OpenAPI compatibility, Android repositories/ViewModels/UI states.
5. **End-to-end tests:** critical tenant workflows across web/mobile/backend/device simulators.
6. **Operational tests:** backup restore, deployment rollback, credential rotation, alerting, and failure recovery.

## Mandatory architecture tests

- Tenant A cannot access Tenant B data through ORM, raw SQL, API, WebSocket, exports, caches, or background jobs.
- Runtime DB role is not owner/superuser/BYPASSRLS and RLS is effective.
- Missing tenant context fails closed.
- Platform-only actions cannot be invoked by tenant administrators.
- Module entitlement is checked server-side even when clients call endpoints directly.
- Module boundaries do not depend on private models of other modules.
- Transaction price/terms snapshots remain unchanged after master data updates.
- Device credentials cannot publish/subscribe outside their registered scope.
- MQTT duplicate/replayed messages do not duplicate business effects.
- Expired or unauthorized actuator commands are rejected; local safety behavior remains available.
- Attendance events are deduplicated and mapped only to employees in the correct tenant.
- Android retries do not create duplicate mutations and conflict behavior is deterministic.

## Database and RLS tests

Run integration tests against PostgreSQL, not SQLite substitutes, for RLS and PostgreSQL-specific behavior. Use a dedicated test database and a runtime role with production-equivalent restrictions. Tests must cover transaction pooling/connection reuse and rollback after tenant context is set.

## Contract tests

Validate OpenAPI and event/MQTT schemas. Keep consumer compatibility fixtures for supported versions. Reject breaking changes without a version bump and migration plan.

## CI expectations

CI should be reproducible, least-privilege, and fast enough to run on every pull request. Separate lint/format/static checks from PostgreSQL/MQTT integration tests when needed, but do not mark an unexecuted suite as passed. Pin or constrain tool versions intentionally and update them through reviewed changes.

## Definition of done

A change is done only when:
- acceptance criteria are met;
- tests relevant to the risk pass;
- authorization and tenant boundaries are reviewed;
- migrations are reversible or have a documented forward-recovery plan;
- API/event/device contracts and docs are updated;
- logs/metrics/audit are sufficient for support;
- no secrets or unrelated changes are included;
- exact verification results are reported.
