# Security Baseline

This is a minimum design baseline, not a completed security assessment.

## Implemented in M2

- Tenant context is resolved and membership-checked server-side.
- PostgreSQL transaction-local settings bind app.tenant_id and app.user_id for authenticated requests.
- RLS is enabled and forced on memberships, module entitlements, audit events, idempotency records, outbox events, and inbox messages.
- Missing tenant context fails closed. A narrow membership-read policy permits an authenticated user to list only their own memberships when no tenant is selected; it does not permit self-inserting memberships.
- RLS has no platform-admin bypass GUC. Platform administrator authority is checked by application permissions; a privileged operation against a tenant-owned row temporarily binds that target tenant rather than opening global database access.
- The restricted supa_runtime role has no superuser, CREATEDB, CREATEROLE, or BYPASSRLS privileges and does not own protected tables.
- Audit events are append-only at the PostgreSQL trigger layer.
- PostgreSQL integration CI switches to the restricted role and verifies ORM and raw-SQL isolation, missing-context denial, forged platform-admin GUC denial, tenant-scoped platform administration, cross-tenant write rejection, and audit immutability.
- M5.2.1-A2 enrollment authorization and issuance-intent tables include forced tenant RLS. Composite foreign keys verify authorization tenant/device against the referenced assignment, intent tenant/device against its authorization, and bound credential/device consistency; integration checks cover cross-tenant visibility and mismatched related-row writes.
- Authenticated requests run in a transaction so transaction-local context is cleared automatically at transaction end.

## Required for every future tenant-owned table

- Include a non-null tenant key.
- Add a tenant-aware index for common access paths.
- Enable and force RLS in a trusted migration.
- Define both USING and WITH CHECK policies using the same transaction-local tenant context contract.
- Grant the runtime role only required DML privileges; never grant table ownership, superuser, or BYPASSRLS.
- Add cross-tenant ORM and raw SQL tests, including inserts and updates.
- Use composite foreign keys/unique constraints where needed to prevent references across tenant boundaries.

## Remaining security work

- RLS integration checks currently cover platform-core tenant tables; future domain modules must add policies and tests for every tenant-owned table.
- The shared runtime role can set custom PostgreSQL GUC values. RLS is defense in depth against accidental unscoped queries, not a boundary against arbitrary SQL execution or SQL injection; parameterization and query safety remain mandatory.
- Background workers must establish and validate tenant/service context before accessing tenant data.
- WebSocket subscriptions, exports, report generation, caches, object storage, and device topics still require their own tenant-isolation tests.
- MFA for privileged accounts, TLS deployment policy, secret rotation, backup/restore drills, incident response, and a formal threat assessment remain outstanding.
- Do not use the migration/owner role as the application runtime role.

## Operational notes

The local PostgreSQL initialization script creates supa_runtime on a fresh database volume and grants default DML privileges to tables created by the configured owner. If a developer already has a persistent volume from before M2, the initialization script will not run again; apply the role/bootstrap SQL manually or recreate the local volume only if its data may safely be discarded.

Run schema migrations with the trusted owner/migration account. Run the application with POSTGRES_APP_USER=supa_runtime and its separate password.
