# Tenancy and Identity Architecture

## Purpose

Define how SUPA identifies people, organizations, memberships, and tenant-owned data without allowing one tenant to read or mutate another tenant's records.

## Identity concepts

- **User:** global human identity and authentication principal.
- **Tenant:** an organization/customer boundary with its own operational data.
- **Membership:** a user's relationship to a tenant, including status and tenant-scoped role/permissions.
- **Platform role:** authority across the SaaS platform; separate from tenant roles.
- **Service principal:** non-human backend integration identity with narrowly scoped permissions.
- **Device principal:** registered physical device identity, credentials, tenant binding, and allowed operations.

A user may have memberships in several tenants. Authentication establishes who the user is; membership and authorization establish what they may do in a selected tenant.

## Tenant resolution

1. Authenticate the principal.
2. Determine the requested tenant context from a route, selected tenant, or token claim.
3. Verify an active membership or explicit platform-level authority.
4. Resolve effective permissions server-side.
5. Enter a database transaction and set tenant context transaction-locally.
6. Execute the operation under application authorization and database RLS.
7. Ensure the transaction ends before the connection returns to the pool.

A tenant ID supplied by a client is only a context selector. It is never authorization evidence.

## PostgreSQL isolation

For every tenant-owned table:
- Include a non-null tenant key.
- Add indexes beginning with tenant key for common tenant-scoped access paths.
- Use composite uniqueness/foreign-key constraints where they prevent cross-tenant references.
- Enable and force RLS where operationally appropriate.
- Define both USING and WITH CHECK policies for reads and writes.
- Ensure runtime roles are not table owners, superusers, or BYPASSRLS.
- Keep migrations and policy ownership in trusted deployment processes.

The application must not rely on connection-global tenant state. Use transaction-local settings so pooled connections cannot leak tenant context across requests. Define and test safe behavior when tenant context is missing: deny access rather than fall back to unrestricted rows.

## Background work and integrations

Every asynchronous job must carry a tenant identifier and actor/service identity, validate them at execution time, and use the same tenant-scoped data boundary. Events include tenant identity in a validated envelope. Consumers must reject malformed or unauthorized tenant references.

WebSocket subscriptions, exports, report generation, object storage paths, caches, search indexes, and device topics must be tenant-aware. Cache keys and object paths must not collide across tenants.

## Cross-tenant access

Cross-tenant operations are exceptional platform capabilities. They require an explicit permission, a defined use case, audit metadata, and tests. Never create a generic bypass that ordinary tenant services can call.

## Identity lifecycle

Define explicit behavior for:
- invitation and membership acceptance;
- membership suspension/removal;
- user deactivation and account recovery;
- tenant suspension/closure;
- service and device credential rotation/revocation;
- audit retention after membership or tenant closure.

A membership removal must revoke access without deleting historical business records.

## Required tests

- Tenant A cannot read or mutate Tenant B rows through ORM or raw SQL.
- Missing tenant context returns no tenant-owned rows and cannot insert tenant-owned rows.
- A user with memberships in A and B sees only the selected authorized tenant.
- Suspended membership cannot access tenant APIs or realtime channels.
- Background tasks cannot run with stale or forged tenant context.
- Cross-tenant foreign-key references are rejected.
- Pooled DB connections do not retain a prior transaction's tenant context.
