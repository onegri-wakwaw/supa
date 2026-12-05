# Initial Architecture Decisions

These decisions establish the starting point. Material changes require a documented rationale.

| ID | Decision | Rationale |
|---|---|---|
| ADR-001 | Django modular monolith first | Lower operational complexity while preserving domain boundaries. |
| ADR-002 | Independent business modules | Modules own domain rules and expose explicit contracts. |
| ADR-003 | Shared PostgreSQL with tenant_id and RLS | Practical initial tenancy model with database-enforced isolation. |
| ADR-004 | Global human identity, tenant-scoped memberships and relationships | One person may work with multiple tenants without sharing commercial data. |
| ADR-005 | Platform-controlled installation and activation | Tenants cannot install code or run privileged migrations. |
| ADR-006 | Native Kotlin Android client | Mobile workflows are first-class, not a web wrapper. |
| ADR-007 | Hybrid hardware integration | ESP32 uses MQTT; attendance terminals use vendor adapters/local gateways. |
| ADR-008 | Transactional outbox/inbox | Reliable event publication and duplicate-safe consumers. |
| ADR-009 | Device identity separate from user identity | Per-device authentication, authorization, lifecycle, and audit. |
| ADR-010 | Transaction price snapshots | Historical documents remain correct when catalog prices change. |

## Open decisions
- Exact Django, Python, and PostgreSQL versions and dependency policy.
- Authentication provider strategy and MFA requirements.
- MQTT broker choice, deployment topology, and certificate lifecycle.
- Attendance vendor/device models and gateway environment.
- Whether telemetry volume warrants TimescaleDB or partitioning.
- Web frontend technology and design system.
- Tenant retention, residency, and backup policies.
