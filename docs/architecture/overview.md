# Architecture Overview

## Goals
SUPA is a modular, multi-tenant business platform for oyster-mushroom producers and the commercial network around them. It supports tenant operations, buyer/customer and supplier connectivity, native mobile workflows, industrial IoT, and attendance hardware.

Start as a Django modular monolith, not microservices per module. Preserve boundaries so components can be extracted later when operational evidence justifies it.

## System context
- Server-rendered web and native Android clients use versioned APIs.
- Django owns business transactions and authorization.
- PostgreSQL is the system of record.
- PostgreSQL RLS protects tenant-owned data.
- MQTT connects registered field devices to IoT ingestion and command boundaries.
- Attendance terminals connect through vendor adapters or tenant-side gateways.
- Redis supports ephemeral coordination, caching, and realtime fan-out.
- Transactional outbox workers integrate external delivery such as FCM.
- Authorized WebSocket channels deliver live updates; push notifications are best-effort hints, not a source of truth.

## Backend boundaries
Platform core owns global identity, authentication, tenant registry, membership, platform roles, relationship authorization primitives, module catalog and entitlements, push endpoint registry, audit, notification infrastructure, API infrastructure, event contracts, and outbox/inbox.

Independent business modules include production, inventory, purchasing, sales, finance, HR, CRM, warehouse, reporting, and IoT management. Each owns its domain rules and persistence. Modules communicate through public application services and versioned domain events, not private model imports.

Business connectivity is a separately bounded capability that composes the existing production/harvest and inventory services. It owns buyer/supplier relationships, portal experiences, catalog/offer publication, reservations and orders. It must not maintain a second stock ledger or reimplement the existing production lifecycle.

Each module declares a manifest: stable key, version, dependencies, permissions, navigation metadata, API namespace, event subscriptions, and migration ownership.

## Module lifecycle
Distinguish available (listed in catalog), installed (trusted platform operator deployed code/schema), and enabled (tenant entitlement allows use). Tenant administrators cannot install code or activate platform modules. Enabling a module must not execute arbitrary schema migrations.

## Tenancy, identity, and portals
Use a shared PostgreSQL database initially. Every tenant-owned business record carries a non-null tenant identifier with appropriate composite constraints and indexes. Resolve tenant context from authenticated membership and server-side authorization; never trust a client-supplied tenant identifier alone.

Enable PostgreSQL RLS for tenant-owned tables. Set tenant context transaction-locally using SET LOCAL. The runtime database role must not be table owner, superuser, or BYPASSRLS. Test ORM and raw SQL access paths.

A person has one global identity and may hold memberships in multiple tenants. The same identity can act as producer staff, buyer/customer, and supplier simultaneously. Buyer and supplier portal access is granted by separate, directional, tenant-owned business relationships with deny-by-default permission codes. A relationship in Tenant A never grants access to Tenant B. Commercial relationships do not automatically create employee memberships.

Buyer, Supplier, and Producer are separate portal experiences, not separate login systems. Portal selection controls navigation only; each endpoint must recheck active membership/relationship and permissions. Buyer data is scoped to the buyer's own orders and grants. Supplier data is scoped to that supplier's purchase orders and grants. Producer operations are scoped to the tenant membership and role.

Transaction prices, taxes, delivery fees, discounts, and commercial terms are immutable snapshots on accepted transaction documents/lines. See [Business Connectivity](business-connectivity.md) for relationship, offer, reservation, and portal contracts.

## API and clients
Expose /api/v1/ REST endpoints with OpenAPI, stable error shapes, pagination, filtering, idempotency for retryable writes, and explicit compatibility policy. Web uses Django sessions where appropriate. Android uses OAuth2/OIDC Authorization Code with PKCE; never embed client secrets in the app.

Android is native Kotlin with Jetpack Compose, CameraX, on-device ML Kit QR scanning, Firebase Cloud Messaging, ViewModel/StateFlow, repositories/use cases, Room, WorkManager, and Navigation Compose. Camera permission is requested only when needed. The server supplies tenant entitlements and navigation metadata; the client only exposes feature implementations shipped in that app version.

Offline writes use client-generated UUIDs, idempotency keys, explicit sync status, and documented conflict resolution. Never assume exactly-once network delivery. QR codes are opaque, versioned resource references; scanning is not authorization and cannot directly commit a transaction.

## Push notifications
The Android app registers FCM tokens against the authenticated global user. Token rotation updates ownership; logout revokes the current token. Backend delivery is asynchronous: a domain transaction writes an outbox event, a worker resolves active authorized recipients and notification preferences, then FCM delivers a minimal notification. The app fetches the current resource through an authenticated API after a tap. Push is not a stock reservation, and stale notification payloads must never be trusted as current inventory.

Harvest availability notifications target only buyers with an active relationship and the explicit availability-notification permission. The notification service does not broadcast stock levels to all users.

## IoT and device integration
Use an MQTT broker such as EMQX or Mosquitto with TLS and per-device credentials/ACLs. Device identities are separate from human accounts and bound to a tenant and device registry record. The M5.1 platform-owned registry, lifecycle, credential boundary, and RLS strategy are documented in [Device Registry](device-registry.md).

Suggested topics: platform/{tenant_id}/devices/{device_id}/telemetry, heartbeat, status, command, command_ack, and configuration.

Choose QoS by message semantics. Consumers tolerate duplicate delivery and persist deduplication keys. Commands require authorization, validation, expiry, acknowledgement, and confirmation of resulting device state. Safety interlocks and local failsafe behavior remain on the device/controller; cloud connectivity must not be the only safety mechanism.

For remote or electrically noisy sensor runs, evaluate RS-485/Modbus and suitable industrial sensors rather than assuming long unshielded I2C/analog runs are reliable. Firmware includes watchdogs, calibration metadata, bounded retries, and controlled OTA.

## Attendance devices
Define a vendor-neutral attendance adapter contract. Vendor-specific SDK/protocol code belongs behind adapters, optionally hosted by a tenant-side gateway when devices are LAN-only or vendor software requires local access.

Normalize events into a common schema while preserving raw source events for audit/reconciliation. Map terminal enrollment/PIN identifiers to tenant employees within that tenant. Deduplicate using device identity plus vendor event identity or a stable derived key. Avoid transferring biometric templates when attendance event data is sufficient.

## Events and realtime
Use a transactional outbox so domain changes and event publication intent commit together. Consumers use inbox/deduplication and versioned event contracts. Keep internal synchronous calls explicit; do not couple modules through direct database access.

Device-to-server telemetry uses MQTT. Server-to-client updates use authenticated WebSocket channels (for example Django Channels with Redis). Push notifications are not a substitute for an authorized live data channel.

## Deployment
Start with reproducible containers: reverse proxy, Django ASGI/WSGI app, worker/scheduler, PostgreSQL, Redis, MQTT broker, and optional private object storage. FCM Admin credentials are injected into the backend worker from a secret manager; never commit service-account JSON or put server credentials in the APK. Keep IoT ingestion/command and attendance gateway interfaces separable even if initially deployed with the backend. Add metrics, structured logs, traces, error reporting, backup automation, and restore drills.

## Quality attributes
Priorities are tenant isolation, auditable transactions, idempotent integrations, graceful offline operation, safe device control, maintainable module boundaries, and observable operations. Set performance and availability targets from measured workloads.
