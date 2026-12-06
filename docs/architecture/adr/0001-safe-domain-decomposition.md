# ADR-001: Safe domain decomposition of the Django platform core

- Status: Accepted for the architecture-alignment refactor
- Date: 2026-12-06
- Scope: Django backend and native Android source organization

## Context

The current backend is a Django modular monolith. Its installed Django app is `platform_core`; `AUTH_USER_MODEL` is `platform_core.User`; its migration history is stored in `platform_core/migrations`. Several distinct responsibilities currently live in flat modules.

Changing Django app labels or moving migration ownership during this refactor would create avoidable migration graph and content-type risk.

## Decision

1. Keep `platform_core` as the installed Django app and keep all existing migration files in `platform_core/migrations`.
2. Introduce Python domain packages under `platform_core`: `identity`, `iam`, `tenants`, `modules`, `events`, `audit`, and `subscriptions`.
3. Move implementation ownership into domain packages incrementally. Keep old flat import paths as compatibility facades while callers are migrated.
4. Keep Django model declarations and their app label stable in this first pass. A future model-package split requires a dedicated migration-state and model-loading design, not a mechanical move.
5. Preserve API routes, serializer payloads, middleware ordering, authentication-before-tenant-RLS behavior, and transaction-local RLS settings.
6. Keep the Android app as one Gradle application module for now, but organize source ownership into `core` and `feature` package boundaries. Extract Gradle modules only when dependency direction and build/test value are demonstrated.
7. Keep integrations (MQTT, attendance, push delivery, device gateways) outside business modules; integration adapters translate external protocols to application/domain contracts.

## Consequences

- Existing imports continue to work during migration.
- No schema migration is intended by this refactor.
- New code must import from its owning domain package; compatibility modules are transitional.
- CI and PostgreSQL RLS tests are required before each structural increment is considered complete.
