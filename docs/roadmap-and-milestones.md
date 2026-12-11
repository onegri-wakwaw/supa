# Detailed Roadmap and Milestone Gates

This roadmap is intentionally staged. A milestone is complete only when its exit criteria are demonstrated; creating folders or placeholder files does not count as implementation.

## M0 — Repository and architecture foundation
**Scope:** repository conventions, authoritative AI context, ADRs, docs, local dependency stack, CI baseline.  
**Exit criteria:** an agent can understand product boundaries from docs; local services start; CI configuration validates; no secrets are committed.

## M1 — Platform core and module engine
**Scope:** Django project; configuration separation; global user identity; tenant registry; membership; platform-vs-tenant permissions; tenant context; module manifest/catalog; available/installed/enabled lifecycle; entitlement-aware API/navigation.  
**Exit criteria:** authenticated user can belong to multiple tenants; tenant context is server-validated; platform-only operations are denied to tenant admins; modules can be catalogued and enabled/disabled without tenant-triggered migrations; tests cover lifecycle and authorization.  
**Implementation:** see [M1 implementation](milestones/m1-platform-core.md).

## M2 — Persistence and integration foundation
**Scope:** PostgreSQL schema conventions; RLS policies; restricted runtime DB role; append-only audit; tenant-scoped idempotency; transactional outbox/inbox; API error/pagination/OpenAPI contracts.  
**Exit criteria:** cross-tenant ORM and raw SQL tests pass with restricted role; missing context fails closed; outbox and inbox persistence is duplicate-safe; migration and PostgreSQL integration checks pass.  
**Implementation:** see [M2 implementation](milestones/m2-persistence-integration.md).

## M3 — Web application foundation
**Scope:** authentication shell, tenant switching, permission-aware navigation, module settings framework, accessible responsive behavior.  
**Exit criteria:** server-authorized tenant switching and route protection; menu visibility reflects entitlement but API remains authoritative; login/logout and tenant session lifecycle work; module settings/navigation are manifest-driven; desktop/mobile layouts are keyboard-usable and responsive; CI covers webapp views.

## M4 — Native Android foundation
**Scope:** Kotlin/Compose app, PKCE auth, secure session lifecycle, tenant switching, local DB, offline mutation queue, FCM token lifecycle, native camera permission flow, CameraX/ML Kit QR scanning.  
**Exit criteria:** Android build and unit tests pass; auth and tenant switching are covered; push token registration/revocation is authenticated and tested; notification permission is runtime-controlled; QR scanner requests camera permission on demand and treats scanned values as untrusted input; unsupported offline actions remain blocked.  
**Implementation:** see [M4 implementation](milestones/m4-native-android.md).

## M5 — Hardware integration foundation
**Scope:** device registry; MQTT ingestion/command contracts; ESP32 firmware skeleton; attendance adapter interface; gateway skeleton.  
**Exit criteria:** per-device auth/ACL; duplicate telemetry/event handling; command expiry/acknowledgement; attendance normalization/deduplication; device loss does not defeat local safety.  
**M5.1 implementation:** see [M5.1 Device Registry](architecture/device-registry.md).  
**M5.2 implementation plan:** see [M5.2 Device Connectivity](milestones/m5-2-device-connectivity.md).
**M5.2.1 Phase A:** see [ESP32/PKI Phase A status and acceptance gates](milestones/m5-2-1-phase-a-poc.md), [A3–A5 execution plan](milestones/m5-2-1-a3-a5-execution-plan.md), [A4/A5 readiness and execution status](milestones/m5-2-1-a4-a5-readiness-2026-12-11.md), [Lab-safe physical reprovisioning](milestones/m5-2-1-lab-safe-physical-reprovisioning.md), [post-provisioning read-only inspection](milestones/m5-2-1-post-provisioning-read-only-inspection.md), [A1 bounded session termination](milestones/m5-2-1-lab-safe-session-termination-a1.md), [A2/A2.1 secure enrollment](milestones/m5-2-1-a2-secure-enrollment.md), and [A2.2 evidence reconciliation](milestones/m5-2-1-a2.2-documentation-evidence-reconciliation.md). Lab-safe physical validation reached on-device CSR generation, but post-provisioning NVS/PHY, BLE Security 2, concrete CA issuance/certificate installation, ESP32-to-Mosquitto mTLS, and production Registry-to-broker synchronization remain open. The new Registry ACL renderer, disposable certificate-profile checks, and Registry-seeded Mosquitto harness are software-only. A2/A2.1 are CA-neutral backend software only; ADR-019 remains Proposed. The A4/A5 readiness pass re-verified both firmware profiles on pinned ESP-IDF 5.5.2 and found A4/A5 acceptance blocked on physical hardware, a Bluetooth host, and a reviewed PoP-capable client.

## M6 — Realtime, notification delivery, and observability
**Implementation:** see [M6 notification delivery](milestones/m6-notification-delivery.md).
**Scope:** tenant-authorized WebSockets; outbox-driven FCM delivery worker; recipient resolution interfaces; notification preferences and quiet hours; provider token cleanup; metrics, structured logs, traces, dashboards, alerting.  
**Exit criteria:** tenant/relationship recipient isolation tests; event-to-delivery correlation; deduplicated retries; invalid tokens deactivated; notification delivery lag and failure indicators are actionable.

## M7 — Production hardening
**Scope:** threat model, load tests, restore drills, release/rollback automation, retention and incident procedures.  
**Exit criteria:** agreed SLO/RPO/RTO; successful restore drill; security review; deployment and rollback runbooks.

## M8 — Business connectivity and role-specific portals
**Implementation:** see [M8 business connectivity](milestones/m8-business-connectivity.md).
**Scope:** global buyer/supplier identities; directional tenant-owned relationships and granular permissions; separate Buyer, Supplier, and Producer portal experiences; producer catalog/offer publication; harvest availability projection from authoritative stock; buyer availability subscriptions; relationship-aware notifications.  
**Exit criteria:** one identity can act in multiple portal contexts; every portal/API route enforces its own scope; buyers and suppliers see only records belonging to their active relationship; tenant isolation and cross-counterparty denial tests pass; offer availability reconciles with eligible harvest stock.

## M9 — Commercial transactions and fulfilment
**Implementation:** see [M9 commercial transactions](milestones/m9-commercial-transactions.md).
**Scope:** buyer orders; atomic stock reservations; idempotent order creation; snapshot prices/fees/terms; supplier purchase orders; delivery/receiving; proof-of-delivery and private media; settlement and reconciliation.  
**Exit criteria:** concurrent buyers cannot oversell stock; replayed requests do not duplicate orders/reservations; historical price snapshots remain unchanged after catalog updates; delivery and settlement transitions are auditable.

## Planning rules
- The existing production lifecycle remains the authoritative producer workflow and is integrated, not redesigned.
- Baglog manufacturing and mushroom cultivation remain independently usable capabilities, including hybrid combinations within one tenant.
- Buyer/supplier relationships are not tenant employee memberships.
- Do not build duplicate inventory ledgers or publish non-saleable harvest stock.
- Every milestone should be decomposed into small issues/PRs with acceptance criteria.
- Keep architecture docs current as implementation reveals necessary changes.
