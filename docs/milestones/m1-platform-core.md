# M1 — Platform Core Implementation

## Scope delivered

M1 introduces the first executable Django project and platform-core application.

- Environment-driven Django settings with SQLite local default and PostgreSQL configuration through environment variables.
- Global human user identity based on unique email.
- Tenant registry with pending, active, suspended, and closed states.
- Tenant memberships with tenant-scoped baseline roles and lifecycle states.
- Separate platform roles; platform administrator authority is not inherited from tenant administrator membership.
- Server-side tenant selection using `X-Tenant-Slug`, accepted only for an active tenant and an active membership, or explicit platform administrator authority.
- Request-local tenant context with cleanup after each request.
- Module catalog with available/installed states and per-tenant enabled/disabled/suspended entitlements.
- Platform-only services and API endpoints for tenant approval, module installation, and tenant module entitlement.
- Authenticated read APIs for the current user, memberships, and enabled tenant modules.
- Django admin registration for core platform records and email-based users.
- Initial database migration and CI checks for Django, migrations, pytest, Ruff, compilation, and Compose configuration.

## API surface

| Method | Endpoint | Authority |
|---|---|---|
| GET | `/api/v1/me/` | Authenticated user |
| GET | `/api/v1/tenants/` | Authenticated user's active memberships |
| GET | `/api/v1/tenant/modules/` | Active validated tenant context |
| GET | `/api/v1/platform/tenants/` | Platform administrator |
| POST | `/api/v1/platform/tenants/{tenant_id}/approve/` | Platform administrator |
| GET | `/api/v1/platform/modules/` | Platform administrator |
| POST | `/api/v1/platform/modules/{module_key}/install/` | Platform administrator |
| PUT | `/api/v1/platform/tenants/{tenant_id}/modules/{module_key}/` | Platform administrator; body `{"enabled": true|false}` |

## Security boundary

The tenant selector is a context selector, never proof of authorization. The server validates tenant status and membership before setting request context. Platform administration endpoints use an explicit platform role check. Tenant administrators cannot install modules or change entitlements.

M1 does **not** claim PostgreSQL row-level isolation. PostgreSQL RLS, a restricted runtime role, transaction-local database tenant context, cross-tenant raw SQL tests, audit, and reliable event infrastructure remain M2 requirements. The current context variable is request-local application context only.

## Known deliberate limits

- Authentication uses Django session authentication. OAuth2/OIDC Authorization Code with PKCE, MFA policy, invitation delivery, and account recovery are not implemented in M1.
- The tenant role set is a minimal baseline. Fine-grained permission catalogs and delegated administration require a later authorization refinement.
- Module metadata is trusted platform-managed data. Tenant-provided code or executable plugins are not supported.
- Installed is a deployment state, not an action that executes migrations at request time. Tenant enablement only changes entitlement state.
- No business modules or tenant-facing web UI are implemented in M1.

## Exit criteria mapping

- Multi-tenant memberships: model and tests.
- Server-validated tenant context: middleware and positive/negative tests.
- Platform-only operations: explicit permission class, application services, and API denial test.
- Module lifecycle: catalog, installation state, tenant entitlement services, and tests.
- Tenant activation does not execute migrations: entitlement service only updates entitlement records.
- Automated verification: GitHub Actions workflow executes system checks, migration drift check, migrations, and platform-core tests.
