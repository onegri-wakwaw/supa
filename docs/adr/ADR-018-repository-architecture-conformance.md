# ADR-018: Repository Architecture Conformance

- Status: Accepted
- Date: 2026-12-06
- Decision owners: SUPA product owner
- Supersedes: none
- Related: ADR-001 through ADR-017; `docs/audits/repository-structure-audit.md`

## Context

The agreed repository blueprint defines explicit ownership boundaries for platform core, business modules, integrations, shared infrastructure, web presentation, native Android, firmware, gateways, contracts, infrastructure, documentation, and cross-cutting tests.

The implementation at the M4 baseline has drifted from that layout: Django platform core is a flat package, the Django webapp owns its templates/static assets, Android packages are not yet separated into `core/` and `feature/`, and business-module/integration/gateway/contract roots are incomplete.

This drift does not justify replacing the modular monolith or changing product behavior. The objective is to make ownership visible in the repository while preserving working behavior.

## Decision

Adopt the following repository layout as the target architecture:

```text
backend/
├── config/
├── platform_core/
│   ├── identity/
│   ├── tenants/
│   ├── iam/
│   ├── modules/
│   ├── events/
│   ├── audit/
│   ├── notifications/
│   └── subscriptions/
├── modules/
│   ├── production/
│   ├── inventory/
│   ├── finance/
│   ├── purchasing/
│   ├── sales/
│   ├── hr/
│   └── reporting/
├── integrations/
│   ├── attendance/
│   ├── iot/
│   ├── mqtt/
│   └── gateways/
├── shared/
│   ├── database/
│   ├── security/
│   ├── observability/
│   └── testing/
└── manage.py

web/
├── templates/
├── static/
├── components/
├── themes/
└── navigation/

android/
├── app/
├── core/
└── feature/

firmware/
├── esp32/
└── device_protocols/

gateways/
├── attendance/
└── device_gateway/

contracts/
├── openapi/
├── events/
├── mqtt/
└── device_protocols/

infrastructure/
├── docker/
├── nginx/
├── mqtt/
├── monitoring/
└── deployment/

docs/
├── architecture/
├── adr/
├── security/
├── api/
└── operations/

tests/
├── integration/
├── security/
├── performance/
└── end_to_end/
```

The exact capability list may evolve through separate ADRs, but ownership categories and dependency direction are normative.

## Implementation constraints

- SUPA remains a Django modular monolith. Directory boundaries are not deployment boundaries.
- Platform core owns cross-tenant identity, tenant lifecycle/membership, IAM, module catalog/entitlements, event infrastructure, audit, notifications, and subscriptions.
- Business modules own their business rules and authoritative data. Cross-module collaboration uses public application services and versioned contracts/events; private model imports are prohibited.
- Integrations contain provider/device adapters and protocol translation. They do not own business ledgers or bypass domain services.
- Shared code is limited to genuinely cross-cutting technical primitives. It must not become a miscellaneous business-logic bucket.
- Django app labels, migration dependencies, migration files, database table names, and migration ownership remain stable during structural moves unless a separate migration ADR explicitly approves a change.
- The root `web/` directory owns presentation assets and reusable UI resources. Django request handlers may remain in `backend/webapp/`; this is not a requirement to move the Django application out of the backend.
- Android starts as one Gradle app module. `core/` and `feature/` are source/package boundaries first; Gradle module extraction requires separate evidence and decision.
- Root `tests/` is for cross-cutting suites. Unit tests may remain colocated with their owning app/module.
- Firmware and gateway directories are populated only with implemented deliverables and their tests/contracts; no empty placeholder architecture is required.
- No Node.js/npm-based web build system is introduced. Server-rendered Django templates remain the web baseline; progressive browser interactivity does not change that decision.

## Migration strategy

Perform incremental, reviewable slices on a dedicated branch. Each slice must:
1. state the user-visible outcome and ownership boundary;
2. map old paths to new paths;
3. preserve imports and public interfaces or provide a compatibility window;
4. verify Django app registration and migration graph;
5. verify URL names, API routes/schema, template lookup, static collection, and Android package/build configuration where affected;
6. include relevant unit, integration, security, and RLS tests;
7. document rollback steps.

Do not bulk-move all files in one commit. Do not mix structural changes with unrelated feature development.

## Alternatives considered

### Keep the current layout

Rejected because it hides ownership boundaries and makes planned module/integration growth harder to govern.

### Rewrite the backend as microservices

Rejected because it adds operational and distributed-transaction complexity without a demonstrated need. The accepted modular monolith already provides the required initial deployment model.

### Rename Django apps and regenerate migrations during the refactor

Rejected because filesystem organization does not justify migration-history churn or changes to stable database identities.

### Split Android into many Gradle modules immediately

Rejected because the current app is still a foundation. Package boundaries can establish ownership first; module extraction can follow build-time or team-ownership evidence.

## Consequences

Positive:
- Repository structure reflects the accepted architecture.
- Business modules, platform capabilities, and integrations gain explicit ownership.
- Cross-cutting tests and contracts have clear homes.
- Future contributors and agents can follow enforceable dependency boundaries.

Costs and risks:
- Imports and package discovery must be handled carefully.
- Django template/static configuration and Android package paths require coordinated changes.
- Partial migration temporarily leaves some code in legacy locations.

## Rollback

Each migration slice is independently revertible. Prefer moves that preserve module/app labels and public import paths. If a slice breaks migration discovery, RLS behavior, URL resolution, or API compatibility, revert that slice rather than weakening checks or continuing the migration.
