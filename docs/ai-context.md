# SUPA — Authoritative Project Context for AI Agents

> Read this document before planning, coding, reviewing, or delegating work. Follow repository-level `AGENTS.md` as the working contract.

## 1. Project identity

**Name:** SUPA  
**Repository:** `onegri-wakwaw/supa`  
**Current foundation branch:** `feat/architecture-foundation`  
**Default branch:** `main`  
**Confirmed product domain:** oyster mushroom cultivation (`budidaya jamur tiram`).

SUPA is a modular, multi-tenant platform for oyster mushroom cultivation businesses. It supports web and native Android clients, optional business modules, ESP32-based IoT monitoring/control, and attendance terminals through vendor adapters or a local gateway.

This is an architecture-first scaffold with an initial product/domain baseline. Read [Product Requirements](product-requirements.md) and [Oyster Mushroom Cultivation Domain](domain/oyster-mushroom-cultivation.md) before implementing business workflows. Those documents distinguish confirmed industry scope from still-open operating policies. Never turn provisional examples into universal rules.

## 2. Product goals

1. Serve multiple independent oyster mushroom cultivation organizations on one SaaS platform.
2. Support cultivation traceability from batches and activities through harvest and product handling.
3. Support kumbung/environment monitoring and safely governed IoT operations.
4. Deliver independently bounded business capabilities.
5. Let the platform operator control module installation and tenant entitlements.
6. Provide responsive web and first-class native Android clients.
7. Integrate ESP32 devices through MQTT and attendance terminals through adapters/gateways.
8. Tolerate intermittent mobile/device connectivity with explicit synchronization semantics.
9. Preserve tenant isolation, auditability, and historical transaction correctness.
10. Start with an operable modular monolith; extract services only when justified.

## 3. Confirmed architecture choices

| Area | Confirmed direction |
|---|---|
| Product domain | Oyster mushroom cultivation |
| Backend | Django modular monolith initially |
| Business module boundaries | Independent, explicit module contracts |
| Database | PostgreSQL, shared database initially, tenant key plus RLS |
| Android | Native Kotlin application |
| IoT | ESP32 communicating through MQTT |
| Attendance hardware | Hybrid integration: vendor adapter and local gateway as required |
| Realtime | MQTT device ingress; authorized WebSocket server-to-client updates |
| Events | Transactional outbox/inbox and duplicate-safe consumers |
| Deployment | Docker Compose for local development |
| Initial work | Scaffold and documentation before detailed implementation |

## 4. Platform roles and authority

- **Platform operator/platform administrator:** manages tenant lifecycle, trusted module installation/deployment, and tenant module entitlements.
- **Tenant administrator:** administers users, settings, and operations within their own tenant. Cannot install code, run platform migrations, or activate platform-level modules.
- **Tenant member:** receives tenant-scoped permissions.
- **Customer/supplier identities:** if enabled, global identity may be shared, but each tenant relationship, permission, agreement, and transaction remains tenant-scoped.
- **Device identity:** separate machine principal with its own credential, tenant binding, scopes, and lifecycle.

Do not collapse platform administration and tenant administration into one unrestricted role.

## 5. Module model

Keep these states distinct:
- **Available:** module appears in the platform catalog.
- **Installed:** trusted platform deployment has made its code and schema version available.
- **Enabled:** a tenant has an entitlement to use the installed module.

Tenant entitlement changes must not trigger arbitrary migrations or code installation. Module manifests declare stable key, semantic version, dependencies, permissions, navigation metadata, API namespace, event contracts/subscriptions, and migration ownership.

## 6. Tenancy and data protection

- A human can have one global identity and memberships in multiple tenants.
- Membership and authorization are tenant-scoped.
- Every tenant-owned business record has an explicit tenant owner.
- Tenant context is resolved and validated server-side; a request header/path is not proof of access.
- PostgreSQL RLS is defense in depth, not a substitute for application authorization.
- Runtime DB role must not be table owner, superuser, or have `BYPASSRLS`.
- Set tenant context transaction-locally, not as persistent pooled-connection state.
- Background jobs, exports, events, WebSockets, and device data preserve and validate tenant context.
- Confirmed commercial documents snapshot historical prices, units, currency, discounts/taxes, and relevant descriptions.

## 7. Client and API model

- Web and Android consume versioned server contracts.
- REST namespace begins at `/api/v1/`; OpenAPI is the contract source.
- Android uses OAuth2/OIDC Authorization Code with PKCE; no embedded client secret.
- Android uses Kotlin and Jetpack Compose, repositories/use cases, local persistence, and durable background sync.
- Server entitlements influence navigation; hiding a menu is not authorization.
- Offline writes use stable client-generated IDs and idempotency keys. Conflict policy is explicit per resource.

## 8. Confirmed business operating models

The owner has explicitly confirmed that SUPA must support all of these, including combinations within one tenant:
- baglog manufacturer selling baglog;
- cultivation operator purchasing ready baglog;
- integrated baglog manufacturing and cultivation;
- hybrid operation that manufactures some baglog and purchases the rest.

Treat these as independently usable capabilities, not mutually exclusive tenant types. Baglog production and cultivation must not have a hard dependency on one another. Baglog lots from internal production and external purchase must preserve provenance and converge on a traceable input contract for cultivation. Do not assume every tenant uses every capability.

The confirmed internal baglog manufacturing workflow has four high-level phases: **Mixing**, **Logging (compaction)**, **Sterilization**, and **Inoculation & Incubation**. One production run may contain multiple Mixing batches; Mixing and Logging each have separate phase-specific material consumption and recipe/preset templates. Presets prefill planned quantities, while confirmed actual usage drives stock issues. Logging records Real Baglog Quantity. Sterilization records fuel as its only material-consumption category. Inoculation records spawn input and may output one or two variety-specific lots, preserving quantities and lineage. Incubation tracks those lots using tenant-configured duration. After incubation, operators must sort and count baglogs, recording the inspected total, good/pass quantity, and bad/fail quantity; discrepancies/adjustments are traceable. Record quantities only: do not add defect/rejection reason fields or categories. Incubation completion alone does not make stock usable or saleable: only confirmed good/pass quantities may be allocated/transferred to a kumbung or sold, while bad/fail quantities are excluded. Inoculation, incubation, and post-incubation sorting remain distinct recorded stages/activities within phase four. Inventory ledger movements occur only on confirmed disposition when the Inventory capability is enabled. Preserve process/configuration versions and actual timestamps. Detailed measurements, machine parameters, quality criteria, and costing remain open for validation.

## 9. Oyster mushroom domain baseline

The initial capability map includes cultivation batches/stages/activities, kumbung/environment, optional internal baglog production, inventory/warehouse, purchasing, sales, finance, people/attendance, IoT operations, and reporting.

Do not assume:
- every tenant manufactures baglog (support purchased and internally produced paths unless owner narrows scope);
- one fixed cultivation-stage sequence applies to all tenants;
- one baglog/rack tracking granularity is mandatory;
- temperature/humidity thresholds or sensor specifications are universal;
- one grading, costing, accounting, or payroll policy applies to all tenants.

Version process definitions and preserve the version used by historical batch records. Separate plans from actual stock movements and actual production/harvest records.

## 10. Hardware model

### ESP32 / IoT
- MQTT over TLS with unique device credentials and topic ACLs.
- Versioned telemetry, heartbeat, status, command, acknowledgement, and configuration messages.
- Duplicate and delayed delivery are normal; consumers deduplicate and validate freshness.
- Actuator commands have authorization, expiry, audit, acknowledgement, and resulting-state confirmation.
- Safety logic and failsafes remain local to the controller/device.

### Attendance terminals
- Vendor-specific communication is isolated behind a stable adapter interface.
- A local gateway may be required for LAN-only devices or vendor SDKs.
- Preserve raw and normalized attendance events separately.
- Map device enrollment identifiers to employees within the owning tenant.
- Do not collect biometric templates unless a confirmed requirement and legal/security review make them necessary.

## 11. Engineering priorities

1. Tenant isolation and privilege boundaries.
2. Correct cultivation/domain ownership and module boundaries.
3. Reliable/idempotent transactions and integrations.
4. Traceability and auditability.
5. Safe hardware control and graceful offline behavior.
6. Maintainability and developer experience.
7. Performance and scale based on observed workload.

## 12. Open decisions

Consult the Product Requirements and domain documents for the complete list. Major open items include cultivation stages/transitions, detailed baglog-stage measurements, machine parameters, quality rules, ready-stock eligibility, and costing within the confirmed four-phase workflow, tracking granularity, recipes and input costing, kumbung structure/capacity, environmental metrics and sensor accuracy, harvest grading, fresh vs processed products, inventory valuation, accounting/payroll scope, hardware vendors/models, offline workflows, and expected scale.

Do not invent answers. Record confirmed changes in the relevant specification and, when architectural, an ADR.

## 13. How to use this context

Before a task:
1. Identify the relevant milestone and module.
2. Read `AGENTS.md` and the relevant product/architecture documents.
3. Inspect implementation and tests to avoid duplicating existing work.
4. Separate confirmed requirements from assumptions and open questions.
5. Implement the smallest coherent increment with tests and documentation.

If documents conflict, do not silently choose. Explain the conflict and ask the owner or propose an ADR.
