# Foundation Roadmap

This is the short milestone summary. For scope, dependencies, and measurable exit criteria, see [Detailed Roadmap and Milestone Gates](roadmap-and-milestones.md).

- **M0 — Repository and architecture foundation:** conventions, AI context, ADRs, docs, local services, CI.
- **M1 — Platform core and module engine:** identity, tenants, memberships, permissions, tenant context, module manifest/catalog/lifecycle, entitlements.
- **M2 — Persistence and integration foundation:** PostgreSQL RLS, audit, idempotency, outbox/inbox, API conventions, OpenAPI.
- **M3 — Web application foundation:** authenticated shell, tenant switching, entitlement-aware navigation, settings framework.
- **M4 — Native Android foundation:** Kotlin/Compose, PKCE authentication, tenant context, local persistence, offline sync.
- **M5 — Hardware integration foundation:** device registry, MQTT, ESP32 contract/firmware skeleton, attendance adapter/gateway.
- **M6 — Realtime and observability:** authorized WebSockets, push, metrics, logs, traces, dashboards, alerting.
- **M7 — Production hardening:** threat modelling, load/isolation tests, backup/restore drills, deployment and rollback.

A milestone is complete only when its acceptance criteria and tests are demonstrated. Candidate business modules must not be implemented in detail until the project owner confirms the first target domain and workflow.
