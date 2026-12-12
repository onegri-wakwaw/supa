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
| ADR-011 | Oyster mushroom cultivation is the confirmed product domain | Product requirements and domain models are grounded in oyster mushroom cultivation. |
| ADR-012 | Support baglog manufacturing, cultivation, integrated, and hybrid operating models | Tenant capabilities remain independently usable; no single exclusive business-model type or hard dependency between baglog production and cultivation. |
| ADR-013 | Baglog manufacturing uses four production phases | Record Mixing, Logging (compaction), Sterilization, and Inoculation & Incubation as four high-level phases; inoculation and incubation remain distinct operational stages, and target incubation duration is tenant-configurable. |
| ADR-014 | Phase-scoped baglog production, recipe presets, and traceable lot transformations | Mixing and Logging have independent material-consumption scopes and recipe presets; Logging records Real Baglog Quantity; Sterilization records fuel-only material consumption; Inoculation can split output into one or two variety lots; incubation duration is tenant-configured. |
| ADR-015 | Post-incubation sorting is required before baglog stock release | Operators sort and count completed-incubation baglogs, recording good/pass and bad/fail quantities. Only confirmed good/pass quantity is eligible for kumbung allocation/transfer or customer sale; bad/fail quantity is excluded from usable and saleable stock. |
| ADR-016 | Django server-rendered web UI with a build-only Tailwind CSS toolchain | Django Templates and server-side views remain the web architecture; Tailwind CLI compiles stylesheet assets at build time only. Node.js is not required at runtime, and browser JavaScript remains progressive enhancement. See ADR-022 for the design-system migration. HTMX may be introduced for specific partial-page interactions when they provide a clear benefit. |
| ADR-017 | PostgreSQL RLS is the database enforcement boundary | Authenticated requests bind tenant and user context with transaction-local settings; tenant tables use ENABLE and FORCE ROW LEVEL SECURITY. RLS has no platform-admin bypass; privileged tenant operations bind the target tenant explicitly. Application runtime uses a non-owner role without superuser or BYPASSRLS. |
| [ADR-018](adr-018-self-hosted-mosquitto.md) | Self-hosted Eclipse Mosquitto for device connectivity | Owner-selected self-hosted Mosquitto broker with mandatory mTLS, registry-backed device identity, deny-by-default per-device topic authorization, separate PKI, and a broker-neutral integration boundary. |
| [ADR-019](adr/0019-device-pki-trust-boundary.md) (Proposed) | Device PKI trust boundary and enrollment ownership | Preserve platform-authorized enrollment, strict identity validation, CA-neutral recoverable issuance, and pending Registry binding; defer CA product, bootstrap trust, and production operator decisions. |
| [ADR-020](decisions/ADR-020-a3-certificate-chain-bounds.md) | A3 device certificate chain bound of 3 CA certificates | Root + up to two intermediates matches the ESP32 frame parser and bounded buffers; the backend rejects wider chains fail-closed rather than enlarging firmware buffers speculatively. |
| [ADR-021](adr/0021-hardware-agnostic-iot-and-automation.md) | Hardware-agnostic IoT devices, tenant onboarding, gateways, and automation | Support SUPA-provided and tenant-provided devices across microcontroller and industrial ecosystems; tenant-scoped registration; platform-governed trust; capability-based direct/gateway connectivity; local and platform automation with safe manual override. |
| ADR-022 | LumaFold design system with Tailwind CSS v4 | Keep the Django-rendered UI and existing server-side routes; use Tailwind CSS v4 CLI only to scan templates and compile static CSS. Store semantic light/dark theme tokens in CSS variables, persist explicit user choice locally, and keep Node.js out of the deployed runtime. |

## Confirmed product decisions

- SUPA serves the oyster mushroom cultivation industry.
- SUPA supports baglog manufacturers, cultivation operators purchasing baglog, integrated operators, and hybrid operators. These are capability combinations, not mutually exclusive tenant classifications.
- Internal baglog production is grouped into four phases: Mixing; Logging (compaction); Sterilization; and Inoculation & Incubation. Inoculation and incubation are separately recorded stages; incubation duration is configured per tenant.
- Mixing can contain multiple batches in one production run. Mixing and Logging have separate material-consumption scopes and recipe presets; presets prefill planned use, not actual stock movement. Logging records Real Baglog Quantity. Sterilization material consumption is fuel only. Inoculation may produce one or two variety-specific lots. Incubation determines eligible ready-for-fruiting/harvest baglog stock.

## Open decisions

- Exact Django, Python, and PostgreSQL versions and dependency policy.
- Authentication provider strategy and MFA requirements.
- PKI implementation and bootstrap trust model, Registry-backed certificate verification, CRL hot reload, and production revocation propagation for MQTT. M5.2.0 validated certificate CN UUID mapping and the ACL-file plugin; see ADR-018 and the M5.2.0 POC findings. ADR-019 remains Proposed; step-ca and Vault PKI are unselected candidates.
- Attendance vendor/device models and gateway environment.
- Whether telemetry volume warrants TimescaleDB or partitioning.
- Tenant retention, residency, and backup policies.
