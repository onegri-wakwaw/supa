# Architecture alignment audit

Baseline: `feat/m4-native-android`, commit `0cb1f3b25da692396fe5e27424d0d2de8591a4aa`.

## Findings

| Blueprint area | Observed state | Refactor direction |
|---|---|---|
| `backend/config` | Present | Retain Django project configuration here |
| `backend/platform_core` | Present as a flat Django app | Introduce domain packages while retaining app label and migration ownership |
| `backend/modules` | Absent | Add business module boundary; do not move platform entitlement/catalog into business modules |
| `backend/integrations` | Absent | Add adapters for external systems separately from business domains |
| `backend/shared` | Absent | Add only genuinely cross-cutting database/security/observability/testing utilities |
| root `web` | Web UI currently under `backend/webapp` | Keep Django app registration stable initially; separate presentation assets/templates by a later compatibility-aware step |
| `android/app` | One Gradle app with auth/data/offline/scanner/notifications/security packages | Establish core/feature source ownership before splitting Gradle modules |
| `contracts` | README-only placeholder | Add versioned API/event/MQTT/device contracts when their consumers are ready |
| `gateways` | Absent | Add independently deployable adapters only when hardware integration is implemented |
| `firmware`, `infrastructure`, `docs` | Present | Expand from concrete delivery needs; avoid empty speculative scaffolding |
| root `tests` | Tests currently colocated with Django apps and Android source sets | Preserve local tests; add cross-boundary integration/security suites at root as needed |

## High-risk invariants

- `AUTH_USER_MODEL = "platform_core.User"` remains unchanged.
- Existing migration files and migration dependencies remain unchanged.
- Existing API URL patterns and response schemas remain unchanged.
- OIDC bearer authentication must run before tenant middleware binds RLS context.
- PostgreSQL RLS continues to use transaction-local `app.tenant_id` and `app.user_id`.
- Global identity and push-device records remain distinct from tenant-owned business records.
- No tenant data access is granted by client-side tenant selection alone.

## Implementation order

1. Establish domain packages and compatibility imports in `platform_core`.
2. Move tenant administration and module entitlement services behind domain ownership.
3. Split event, audit, and idempotency persistence APIs without changing semantics.
4. Add business-module and integration boundaries.
5. Organize Android core and feature source ownership; keep Gradle application entry point stable.
6. Move web presentation concerns only after Django template/static discovery and URL compatibility are covered by tests.
7. Run lint, Django checks, migration drift checks, full tests, and PostgreSQL RLS tests.
