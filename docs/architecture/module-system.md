# Module System Architecture

## Goals

Allow the platform to evolve through independently bounded business capabilities without turning every module into a separately deployed service.

## Module contract

A module manifest should contain at least:
- immutable `key` (machine identifier);
- display name and description;
- semantic version and compatibility range;
- owner/team and lifecycle status;
- dependencies and optional integrations;
- permission declarations;
- navigation declarations;
- API namespace and schema version;
- domain events published/subscribed;
- migration package/version and deployment requirements;
- capability flags and supported client platforms.

The manifest is declarative metadata. It must not be an executable plugin loaded from tenant-controlled content.

## Ownership and dependencies

A module owns its domain models, business rules, migrations, application services, tests, and public contracts. Another module must not import its private models or reach into its tables.

Allowed collaboration:
1. A public application service for synchronous work within the same deployment.
2. A versioned domain/integration event for asynchronous collaboration.
3. A public versioned API when crossing a process boundary.

Dependencies must be declared and acyclic. Shared low-level primitives belong in platform core only when genuinely cross-cutting; do not turn core into a dumping ground for business logic.

## Lifecycle

- **Catalog/available:** platform metadata is visible.
- **Installed:** code and compatible schema have been deployed by a trusted operator.
- **Enabled:** tenant entitlement grants access to the installed module.
- **Suspended/disabled:** tenant access is revoked without destructive schema removal.
- **Upgraded:** trusted deployment migrates module version with compatibility and rollback planning.
- **Uninstalled:** only possible through a controlled platform operation after data-retention and dependency checks.

Tenant administrators may configure module settings and users inside their authority but cannot install/uninstall modules or grant their own entitlement.

## Runtime authorization

The backend must check:
- module is installed and compatible;
- tenant entitlement is active;
- user/service/device has the required permission;
- resource belongs to the selected tenant;
- any module-specific policy is satisfied.

Frontend navigation is a convenience derived from server metadata, not a security boundary.

## Data and migrations

A tenant enabling a module must not run arbitrary migrations. Prefer platform-managed migrations that are backward-compatible and deploy before feature enablement. Separate schema deployment from tenant entitlement activation. Destructive schema changes require staged migration, backfill, observability, and rollback/forward-fix plans.

## Events

Each event has a stable name, schema version, event ID, occurred-at timestamp, tenant context where relevant, actor/source identity, correlation/causation IDs, and payload. Consumers validate schema and authorization, deduplicate, and tolerate out-of-order delivery where possible.

## Failure behavior

If a module is disabled or not entitled, APIs deny access even if a client calls them directly. In-flight jobs and events must have documented behavior when an entitlement changes. Disabling access must not silently delete data or invalidate historical reports.

## Required tests

- A tenant without entitlement cannot call module APIs directly.
- Disabling a module removes access without deleting tenant data.
- Tenant administrators cannot alter platform installation or entitlement state.
- Missing dependencies and incompatible versions block installation/activation.
- A module can be tested without importing another module's private internals.
- Navigation metadata never grants authorization by itself.
