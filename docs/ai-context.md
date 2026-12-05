# SUPA — Authoritative Project Context for AI Agents

> Read this document before planning, coding, reviewing, or delegating work. It is the compact source of truth for project intent. Follow repository-level `AGENTS.md` as the working contract.

## 1. Project identity

**Name:** SUPA  
**Repository:** `onegri-wakwaw/supa`  
**Current foundation branch:** `feat/architecture-foundation`  
**Default branch:** `main`

SUPA is being established as a modular, multi-tenant platform. Its architecture must support multiple organizations (tenants), optional business capabilities, web and native Android clients, IoT devices based on ESP32, and attendance terminals from different vendors.

This is an architecture-first scaffold. Do not assume that a full business domain, production workflow, accounting policy, vendor device model, or user interface has already been specified. Build reusable platform foundations and record unresolved requirements rather than guessing.

## 2. Product goals

1. Provide a shared platform for multiple independent tenant organizations.
2. Allow business capabilities to be delivered as independently bounded modules.
3. Let the platform operator control which modules are installed and which tenants are entitled to use them.
4. Provide a responsive web experience and a first-class native Android experience.
5. Integrate ESP32 devices for telemetry and controlled actions using MQTT.
6. Integrate fingerprint/attendance terminals through adapters and, where necessary, a local gateway.
7. Support reliable operation under intermittent mobile/device connectivity.
8. Preserve tenant isolation, traceability, and historical transaction correctness.
9. Start with an operable modular monolith and evolve only when scale or team boundaries justify extraction.

## 3. Confirmed architecture choices

| Area | Confirmed direction |
|---|---|
| Backend | Django modular monolith initially |
| Business module boundaries | Independent, explicit module contracts |
| Database | PostgreSQL, shared database initially, tenant key plus RLS |
| Android | Native Kotlin application |
| IoT | ESP32 communicating through MQTT |
| Attendance hardware | Hybrid integration: vendor adapter and local gateway as required |
| Realtime | MQTT device ingress; authorized WebSocket server-to-client updates |
| Events | Transactional outbox/inbox and duplicate-safe consumers |
| Deployment | Docker Compose for local development; production topology remains to be specified |
| Initial work | Establish scaffold and documentation before detailed business features |

## 4. Platform roles and authority

The initial authority model distinguishes:
- **Platform operator/platform administrator:** operates the SaaS platform, manages tenant lifecycle, trusted installation/deployment of modules, and tenant module entitlements.
- **Tenant administrator:** administers users, settings, and operations within their own tenant. Cannot install code, run platform migrations, or activate platform-level modules.
- **Tenant member:** receives tenant-scoped permissions.
- **External/customer/supplier identities:** model only when the product domain confirms their requirements; relationships and commercial data must remain tenant-scoped.
- **Device identity:** separate machine principal with its own credential, tenant binding, scopes, and lifecycle.

Do not collapse platform administration and tenant administration into one unrestricted superuser role.

## 5. Module model

Keep these states distinct:
- **Available:** module appears in the platform catalog.
- **Installed:** trusted platform deployment has made its code and schema version available.
- **Enabled:** a tenant has an entitlement to use the installed module.

A tenant entitlement change must not trigger arbitrary migrations or code installation. A module manifest should declare a stable key, semantic version, dependencies, permissions, navigation metadata, API namespace, event contracts/subscriptions, and migration ownership.

## 6. Tenancy and data protection

- A human can have one global identity and memberships in multiple tenants.
- Membership and authorization are tenant-scoped.
- Every tenant-owned business record has an explicit tenant owner.
- Tenant context is resolved and validated by the server; a request header or path parameter is not proof of access.
- PostgreSQL RLS is defense in depth, not a substitute for application authorization.
- The runtime database role must not be a table owner, superuser, or have `BYPASSRLS`.
- Set tenant context transaction-locally, not as persistent pooled-connection state.
- Background jobs, exports, events, WebSockets, and device data must preserve and validate tenant context.
- Transaction prices and terms must be stored as snapshots on historical transaction documents/lines.

## 7. Client and API model

- Web and Android are clients of versioned server contracts.
- REST API namespace begins at `/api/v1/`; OpenAPI is the contract source.
- Android uses OAuth2/OIDC Authorization Code with PKCE; no embedded client secret.
- Android uses Kotlin and Jetpack Compose with a repository/use-case boundary, local persistence, and durable background sync.
- Server entitlements influence navigation and feature access. Hiding a menu is not authorization.
- Offline writes use stable client-generated IDs and idempotency keys. Conflict policy is explicit per resource.

## 8. Hardware model

### ESP32 / IoT
- MQTT over TLS with unique device credentials and topic ACLs.
- Versioned telemetry, heartbeat, status, command, command acknowledgement, and configuration messages.
- Duplicate and delayed delivery are normal; consumers deduplicate and validate message freshness.
- Actuator commands have authorization, expiry, audit, acknowledgement, and resulting-state confirmation.
- Safety logic and failsafes must remain local to the controller/device.

### Attendance terminals
- Vendor-specific communication is isolated behind a stable adapter interface.
- A local gateway may be required for LAN-only devices or vendor SDKs.
- Preserve raw events and normalized events separately for audit and reconciliation.
- Map device enrollment identifiers to employees within the owning tenant.
- Do not collect biometric templates unless a confirmed requirement and legal/security review make them necessary.

## 9. Engineering priorities

In order:
1. Tenant isolation and privilege boundaries.
2. Correct domain ownership and module boundaries.
3. Reliable/idempotent transactions and integrations.
4. Traceability and auditability.
5. Safe hardware control and graceful offline behavior.
6. Maintainability and developer experience.
7. Performance and scale based on observed workload.

## 10. What is not yet decided

Do not invent final answers for:
- Exact business vertical, domain workflows, module list, and detailed entities.
- Web frontend framework and design system.
- Authentication provider, MFA policy, and account recovery.
- Exact roles/permission matrix beyond platform-vs-tenant authority.
- Commercial plans, billing, quotas, and subscription rules.
- Attendance hardware vendors, models, protocols, and gateway OS.
- Exact ESP32 board, sensor models, actuator types, electrical design, and safety certification.
- MQTT broker choice and production HA topology.
- Data retention, residency, backup RPO/RTO, and production SLOs.
- Whether telemetry needs TimescaleDB or a separate time-series store.
- Exact production deployment/cloud provider.

Record decisions as ADRs only after the owner confirms them.

## 11. How to use this context

Before a task:
1. Identify the relevant milestone and module.
2. Read the specific architecture document linked from `docs/README.md`.
3. Inspect implementation and tests to avoid duplicating existing work.
4. List assumptions and unresolved questions.
5. Implement the smallest coherent increment with tests and documentation.

If a task conflicts with this document, do not silently choose one. Explain the conflict and ask the owner or propose an ADR.
