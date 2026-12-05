# Foundation Roadmap

## M0 — Architecture foundation
Repository conventions, architecture documentation, decision log, environment templates, and CI baseline.

## M1 — Platform core and module engine
Identity, tenant membership, permission model, tenant context, module catalog/manifest, lifecycle and entitlement checks.

## M2 — Persistence and integration foundation
PostgreSQL RLS, migrations, audit, outbox/inbox, idempotency, API conventions, OpenAPI.

## M3 — Web application foundation
Authenticated shell, tenant switching, entitlement-aware navigation, settings framework, accessible responsive UI.

## M4 — Native Android foundation
Authentication with PKCE, tenant context, Compose shell, secure token handling, local persistence, offline sync.

## M5 — Device integration foundation
Device registry, MQTT ingestion/commands, ESP32 contract and firmware skeleton, attendance adapter and gateway skeleton.

## M6 — Realtime and operational visibility
Authorized WebSockets, push notifications, metrics, logs, traces, dashboards, alerting.

## M7 — Production hardening
Threat modelling, load and isolation tests, backup/restore drills, deployment automation, release and rollback procedures.

Each milestone needs acceptance criteria, automated tests, and a reviewed migration/rollback plan.
