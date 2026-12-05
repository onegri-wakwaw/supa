# Architecture Overview

## Goals
SUPA is a modular, multi-tenant business platform supporting independent tenant organizations, optional business capabilities, native mobile workflows, industrial IoT telemetry/control, and attendance hardware integrations.

Start as a Django modular monolith, not microservices per module. Preserve boundaries so components can be extracted later when operational evidence justifies it.

## System context
- Web and native Android clients use versioned APIs.
- Django owns business transactions and authorization.
- PostgreSQL is the system of record.
- MQTT connects registered field devices to IoT ingestion and command boundaries.
- Attendance terminals connect through vendor adapters or tenant-side gateways.
- Redis supports ephemeral coordination, caching, and realtime fan-out.
- Authorized WebSocket channels deliver live updates; push notifications are separate.

## Backend boundaries
Platform core owns identity, authentication, tenant registry, membership, authorization, module catalog and entitlements, audit, notifications, API infrastructure, event contracts, and outbox/inbox.

Independent business modules include production, inventory, purchasing, sales, finance, HR, CRM, warehouse, reporting, and IoT management. Each owns its domain rules and persistence. Modules communicate through public application services and versioned domain events, not private model imports.

Each module declares a manifest: stable key, version, dependencies, permissions, navigation metadata, API namespace, event subscriptions, and migration ownership.

## Module lifecycle
Distinguish available (listed in catalog), installed (trusted platform operator deployed code/schema), and enabled (tenant entitlement allows use). Tenant administrators cannot install code or activate platform modules. Enabling a module must not execute arbitrary schema migrations.

## Tenancy and identity
Use a shared PostgreSQL database initially. Every tenant-owned business record carries a non-null tenant identifier with appropriate composite constraints and indexes. Resolve tenant context from authenticated membership and server-side authorization; never trust a client-supplied tenant identifier alone.

Enable PostgreSQL row-level security (RLS) for tenant-owned tables. Set tenant context transaction-locally using SET LOCAL. The runtime database role must not be table owner, superuser, or BYPASSRLS. Test ORM and raw SQL access paths.

A person has one global identity and may hold memberships in multiple tenants. Customer/supplier relationships, permissions, and transactions are tenant-scoped. A global customer/supplier identity does not expose one tenant's commercial data to another. Store transaction prices and commercial terms as immutable snapshots on transaction documents/lines.

## API and clients
Expose /api/v1/ REST endpoints with OpenAPI, stable error shapes, pagination, filtering, idempotency for retryable writes, and explicit compatibility policy. Web uses Django sessions where appropriate. Android uses OAuth2/OIDC Authorization Code with PKCE; never embed client secrets in the app.

Android is native Kotlin with Jetpack Compose, ViewModel/StateFlow, repositories/use cases, Room, WorkManager, Navigation Compose, and dependency injection. The server supplies tenant entitlements and navigation metadata; the client only exposes feature implementations shipped in that app version.

Offline writes use client-generated UUIDs, idempotency keys, explicit sync status, and documented conflict resolution. Never assume exactly-once network delivery.

## IoT and device integration
Use an MQTT broker such as EMQX or Mosquitto with TLS and per-device credentials/ACLs. Device identities are separate from human accounts and bound to a tenant and device registry record.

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
Start with reproducible containers: reverse proxy, Django ASGI/WSGI app, worker/scheduler, PostgreSQL, Redis, MQTT broker, and optional object storage. Keep IoT ingestion/command and attendance gateway interfaces separable even if initially deployed with the backend. Add metrics, structured logs, traces, error reporting, backup automation, and restore drills.

## Quality attributes
Priorities are tenant isolation, auditable transactions, idempotent integrations, graceful offline operation, safe device control, maintainable module boundaries, and observable operations. Set performance and availability targets from measured workloads.
