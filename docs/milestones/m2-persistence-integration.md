# M2 — Persistence and Integration Foundation

## Implemented scope

### PostgreSQL tenant isolation
- RLS is enabled and forced on Membership, TenantModuleEntitlement, AuditEvent, IdempotencyRecord, OutboxEvent, and InboxMessage.
- Policies use transaction-local app.tenant_id; Membership additionally uses app.user_id only when no tenant is selected so a user can list their own memberships.
- Missing tenant context fails closed for all tenant-owned records other than the narrow own-membership read path. The membership exception does not permit inserting or changing membership rows.
- RLS contains no platform-admin bypass flag. Platform administration is authorized by the application role check; operations against tenant-owned rows temporarily bind the specific target tenant and restore the previous context afterward.
- Authenticated requests run in a transaction and bind tenant/user context with PostgreSQL set_config(..., true); transaction end clears context for pooled connections.
- Audit and outbox records require a tenant. Tenant-less platform audit/event storage is not part of M2.

### Database runtime role
- Local Compose provisions supa_runtime with LOGIN, NOINHERIT, NOBYPASSRLS, and without superuser, CREATEDB, or CREATEROLE.
- Migrations run using the trusted database owner/migration account.
- Application runtime uses the restricted account through POSTGRES_APP_USER and POSTGRES_APP_PASSWORD.
- The runtime role must not own protected tables.

### Audit and reliable integration primitives
- Audit events record actor, tenant, action, resource, metadata, correlation ID, IP, user agent, and timestamp.
- PostgreSQL trigger rejects audit UPDATE and DELETE.
- Idempotency records are tenant-scoped, hash canonical request payloads, retain completed response status/body, and reject key reuse with a different payload.
- Outbox events are stored in the same transaction as the business write. Workers claim due events using SELECT FOR UPDATE SKIP LOCKED, persist a unique claim token and lease expiry, and acknowledge/retry only with the current token.
- Inbox deduplication is tenant-scoped by tenant, source, and message ID, so repeated deliveries resolve to the existing row.
- These are persistence primitives; no broker publisher/consumer worker or exactly-once transport is claimed in M2.

### API contracts
- Consistent error envelope with stable machine code and optional field errors.
- Page-number pagination: default 50, maximum 200.
- OpenAPI at /api/schema/, Swagger UI at /api/docs/.

## PostgreSQL verification

The CI PostgreSQL job applies migrations as the owner account, creates a separate restricted runtime role, and switches to it for integration checks. It verifies role attributes and table ownership, own-membership visibility without tenant selection, ORM and raw-SQL isolation across all six RLS tables, denial with missing context, rejection of forged platform-admin GUC values, tenant-scoped platform entitlement changes, cross-tenant write rejection, and append-only audit enforcement.

## Deliberate limits

- RLS is applied to the tenant-owned platform-core tables present in M2. Every future business-module table must add tenant key, indexes, RLS policy, grants, and cross-tenant tests in its own migration.
- The application-level tenant GUC is a defense-in-depth boundary against missing tenant filters; it is not a substitute for preventing SQL injection or arbitrary SQL execution under the shared runtime role.
- Background workers must explicitly establish tenant/service context; worker execution and broker delivery are not implemented here.
- WebSocket, export, object-storage, cache, device, and report isolation remain future work.
- API authentication remains Django session authentication from M1; OAuth2/OIDC PKCE and MFA are later milestones.
- Audit storage is append-only at the database trigger level, but immutable backups, retention policy, external tamper evidence, and export workflows are not implemented.

## Exit criteria

- [x] PostgreSQL migrations apply cleanly.
- [x] Runtime role has no superuser/BYPASSRLS/CREATEDB/CREATEROLE and does not own protected tables.
- [x] Missing tenant context returns zero tenant-owned rows.
- [x] Tenant A cannot read or write Tenant B records through Django ORM or raw SQL under the runtime role.
- [x] A user can list only their own memberships without selecting a tenant.
- [x] Audit rows reject UPDATE and DELETE.
- [x] Inbox duplicate delivery resolves to one row.
- [x] Same idempotency key and payload replays; different payload is rejected.
- [x] Outbox claims use leases; stale workers cannot acknowledge a newer claim.
- [x] Outbox and inbox persistence is duplicate-safe.
- [x] API error, pagination, and schema endpoints are covered by tests.
