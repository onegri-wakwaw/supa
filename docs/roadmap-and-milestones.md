# Detailed Roadmap and Milestone Gates

This roadmap is intentionally staged. A milestone is complete only when its exit criteria are demonstrated; creating folders or placeholder files does not count as implementation.

## M0 — Repository and architecture foundation
**Scope:** repository conventions, authoritative AI context, ADRs, docs, local dependency stack, CI baseline.  
**Exit criteria:** an agent can understand product boundaries from docs; local services start; CI configuration validates; no secrets are committed.

## M1 — Platform core and module engine
**Scope:** Django project; configuration separation; global user identity; tenant registry; membership; platform-vs-tenant permissions; tenant context; module manifest/catalog; available/installed/enabled lifecycle; entitlement-aware API/navigation.  
**Exit criteria:** authenticated user can belong to multiple tenants; tenant context is server-validated; platform-only operations are denied to tenant admins; modules can be catalogued and enabled/disabled without tenant-triggered migrations; tests cover lifecycle and authorization.  
**Implementation:** see [M1 implementation](milestones/m1-platform-core.md). CI passed on M1 branch head.

## M2 — Persistence and integration foundation
**Scope:** PostgreSQL schema conventions; RLS policies; restricted runtime DB role; append-only audit; tenant-scoped idempotency; transactional outbox/inbox; API error/pagination/OpenAPI contracts.  
**Exit criteria:** cross-tenant ORM and raw SQL tests pass with restricted role; missing context fails closed; outbox and inbox persistence is duplicate-safe; migration and PostgreSQL integration checks pass.  
**Implementation:** see [M2 implementation](milestones/m2-persistence-integration.md).

## M3 — Web application foundation
**Scope:** authentication shell, tenant switching, permission-aware navigation, module settings framework, accessible responsive behavior.  
**Exit criteria:** server-authorized tenant switching and route protection; menu visibility reflects entitlement but API remains authoritative; login/logout and tenant session lifecycle work; module settings/navigation are manifest-driven; desktop/mobile layouts are keyboard-usable and responsive; CI covers webapp views.

## M4 — Native Android foundation
**Scope:** Kotlin/Compose app, PKCE auth, secure session lifecycle, tenant switching, local DB, offline mutation queue.  
**Exit criteria:** auth and tenant switching tested; offline mutations replay idempotently; unsupported offline actions are clearly blocked.

## M5 — Hardware integration foundation
**Scope:** device registry; MQTT ingestion/command contracts; ESP32 firmware skeleton; attendance adapter interface; gateway skeleton.  
**Exit criteria:** per-device auth/ACL; duplicate telemetry/event handling; command expiry/acknowledgement; attendance normalization/deduplication; device loss does not defeat local safety.

## M6 — Realtime and observability
**Scope:** tenant-authorized WebSockets, push notifications, metrics, structured logs, traces, dashboards, alerting.  
**Exit criteria:** tenant channel isolation tests; correlation across API/events/devices; actionable health and lag indicators.

## M7 — Production hardening
**Scope:** threat model, load tests, restore drills, release/rollback automation, retention and incident procedures.  
**Exit criteria:** agreed SLO/RPO/RTO; successful restore drill; security review; deployment and rollback runbooks.

## Planning rules
- Do not implement all candidate business modules before the core platform is proven.
- Select the first business module only after the owner confirms the domain and its critical workflow.
- Every milestone should be decomposed into small issues/PRs with acceptance criteria.
- Keep architecture docs current as implementation reveals necessary changes.
