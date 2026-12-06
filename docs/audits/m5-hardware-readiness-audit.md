# M5 Hardware Integration Readiness Audit

- Repository: `onegri-wakwaw/supa`
- Audit scope: M5 — Hardware integration foundation (device registry; MQTT ingestion/command contracts; ESP32 firmware skeleton; attendance adapter interface; gateway skeleton)
- Branch under work: dedicated audit branch (not merged to `main`)

## Summary

SUPA currently has M1–M4 core implemented (identity, tenants, memberships, module entitlements, audit, idempotency, outbox/inbox persistence primitives, web app, native Android Kotlin app). The M5 scope items — device registry, MQTT ingestion/command contracts, ESP32 firmware, attendance adapter/gateway — are **not implemented**: there is no device model, no MQTT broker client/worker, no ESP32 firmware sources, no attendance adapter or gateway code. The repository contains contract documentation and infra scaffolding (Mosquitto container with anonymous local-dev config), but no code, tests, or deployment profile for per-device auth/ACL, telemetry/heartbeat/status/command/command_ack/configuration message contracts, duplicate/delayed message handling, command expiry/acknowledgement/audit, or attendance normalization/deduplication. The Mosquitto configuration explicitly states that production must use TLS, authentication, and per-device topic ACLs; this is not configured.

## Existing implementation and evidence

Confirmed requirements (documentation only, not code):

- M5 scope and exit criteria: `docs/roadmap-and-milestones.md` (M5 section).
- Common message envelope requirements: schema/event name and version; unique message/event ID; occurred-at UTC timestamp; tenant ID and device/service identity; correlation and causation IDs; producer identity; payload schema and validation; idempotency/deduplication key; freshness/expiry. Never trust tenant IDs or device IDs in a payload without checking them against authenticated principal and registry state. (`docs/architecture/integration-contracts.md`)
- MQTT topic convention: `platform/{tenant_id}/devices/{device_id}/{message_type}`; message types: telemetry, heartbeat, status, command, command acknowledgement, configuration; broker ACLs must bind a device credential to only its own tenant/device topics; wildcard access denied unless explicitly required. (`docs/architecture/integration-contracts.md`, `docs/architecture/overview.md`)
- Telemetry schema fields: measurement name, value, unit, observed timestamp, received timestamp, quality/status, calibration/device metadata when applicable; preserve raw input; separate current/latest state from history. (`docs/architecture/integration-contracts.md`)
- Commands and actuators: command ID, tenant/device target, requested action, issued-at, expiry, actor, authorization context, correlation ID; device acknowledgement must identify accepted/rejected/expired status; report actual resulting state separately from command receipt; rate limits, safety interlocks, command allowlists, local failsafes; cloud loss must not leave an actuator unsafe. (`docs/architecture/integration-contracts.md`)
- Attendance adapter contract: source vendor/model and device ID; tenant ID resolved through registered device assignment; vendor event ID or stable dedup key; employee enrollment identifier (not assumed globally unique); event timestamp and timezone/offset; event type/direction if supported; received-at; raw payload reference and adapter version; preserve raw event separately; resolve employee mapping only within the tenant; handle clock drift, duplicates, device resets, delayed sync; do not assume all terminals have the same event semantics. (`docs/architecture/integration-contracts.md`)
- Gateway requirements: own registered identity, encrypted credentials, least-privilege tenant/device assignment, durable retry queue, health reporting, safe upgrade; must not become an unrestricted tunnel. (`docs/architecture/integration-contracts.md`)
- ESP32 expected capabilities: MQTT over TLS with per-device credentials and topic ACLs; versioned telemetry, heartbeat, status, command, acknowledgement payloads; watchdog, bounded reconnect/backoff, local buffering where appropriate, OTA policy; sensor calibration metadata and health diagnostics; local safety interlocks and failsafe; never make cloud connectivity a prerequisite for safe local operation. (`firmware/README.md`)
- Adapter/security rules: treat all device/broker/provider payloads as untrusted; authenticate devices independently from human sessions; resolve tenant ownership server-side; use idempotency, replay protection, and audit trails for inbound commands; hardware/network failure must not bypass local actuator safety limits; provider secrets in deployment secret storage. (`backend/integrations/README.md`)
- At-least-once delivery semantics: outbox/inbox pattern does not claim exactly-once transport; consumers must make state changes idempotent and preserve correlation/causation metadata. (`docs/architecture/integration-contracts.md`)

Existing implementation (code, not docs):

- Identity, tenant, membership, authorization, module entitlement: `backend/platform_core/models/`, `backend/platform_core/iam/`, `backend/platform_core/tenants/`.
- Tenant-scoped DB access with transaction-local tenant context: `backend/platform_core/tenants/context.py`, `backend/platform_core/tenants/middleware.py`; RLS migration: `backend/platform_core/migrations/0003_tenant_row_level_security.py`; runtime role script: `infrastructure/postgres/01-create-runtime-role.sh`.
- Audit append-only: `backend/platform_core/audit/persistence.py`.
- Idempotency: `backend/platform_core/persistence.py`.
- Transactional outbox claim with `SKIP LOCKED`: `backend/platform_core/events/persistence.py`, `backend/platform_core/migrations/0004_outbox_claim_leases.py`.
- Inbox duplicate handling requirement (semantic, per docs; no code).
- API conventions: `backend/platform_core/api.py`, `backend/platform_core/api_errors.py`, `backend/platform_core/pagination.py`.
- Push device registration/revocation (not hardware device registry): `backend/platform_core/models/integrations.py`, `backend/platform_core/api.py`, `backend/platform_core/api_urls.py`.
- Native Android Kotlin app: `android/app/src/main/java/com/supa/mobile/core/...` (auth, data, offline sync, notifications).
- Infra scaffolding: `compose.yaml`, `infrastructure/mqtt/mosquitto.conf` (anonymous, local-dev only), `firmware/README.md`.
- Tests: `backend/platform_core/tests/`, `backend/webapp/test_webapp.py`; CI: `.github/workflows/ci.yml`.

Not present (verified by grep over the repository):

- No `Device`, `Telemetry`, `Heartbeat`, `Command`, `CommandAck`, or `Attendance` model in any Python file.
- No MQTT client, broker integration, ingestion worker, or device topic handling in any `.py` or `.kt` file.
- No ESP32 firmware project (only `firmware/README.md`).
- No attendance adapter or gateway code.
- No per-device credential storage, device registry API, or per-device topic ACL configuration in deployment.
- No tests for MQTT/telemetry/command/attendance/device registry.

## Missing capabilities

1. Device registry (model, registration/revocation API, device→tenant binding, credential storage).
2. MQTT ingestion/command contracts (versioned envelopes and payload schemas for telemetry, heartbeat, status, command, command_ack, configuration).
3. Duplicate and delayed message handling (dedup keys, freshness policy, at-least-once semantics).
4. Command authorization, expiry, acknowledgement, and audit semantics (actor/permission checks, command expiry, ack accepted/rejected/expired, actual resulting state confirmation).
5. ESP32 firmware skeleton (toolchain choice open).
6. Attendance adapter interface and gateway skeleton (normalization, dedup, tenant-resolved employee mapping).
7. Per-device auth/ACL and TLS in deployment (mosquitto currently anonymous).
8. Local failsafe/safety interlock behavior on the device (documented requirement only).

## Security and architectural risks

- `infrastructure/mqtt/mosquitto.conf` allows anonymous connections on `0.0.0.0:1883`; production requires TLS + authentication + per-device topic ACLs (explicit comment in the file).
- No device registry means tenant binding of devices cannot be validated; contract forbids trusting payload-supplied tenant/device IDs.
- No device credential storage/secrets management (must live in deployment secret storage).
- Actuator safety rules (rate limits, allowlists, safety interlocks, local failsafe; cloud loss must not leave an actuator unsafe) are documented but unimplemented.
- At-least-once delivery means dedup must be implemented; none exists.
- Push device concept (`PushDevice.device_id` is a free-text string) is unrelated to a hardware device registry; no model conflates them.
- No M5 tests; CI has no M5 job.

## Dependencies on M1–M4

- M1: identity/tenant/membership/authorization and tenant context binding required to authorize device principals and resolve tenant ownership.
- M2: RLS on future device/telemetry/command/attendance tables (runtime role restriction preserved), audit append-only, idempotency, outbox claim, inbox dedup semantics.
- M3: web client unchanged; operator views for device registry via existing API conventions.
- M4: Android app consumes versioned device/auth updates via existing PKCE/OIDC API conventions; offline queue behavior must not break.

## Recommended small implementation tasks (proposed)

- T1: Device model + migrations (device identity, tenant binding, credential reference, allowed operations).
- T2: Broker hardening: per-device credentials and topic ACLs (TLS for production); anonymous stays local-dev only.
- T3: Versioned MQTT message envelope + payload schemas for telemetry, heartbeat, status, command, command_ack, configuration.
- T4: Ingestion worker: registry-based tenant binding check, dedup (device identity + vendor event identity/idempotency key), freshness policy, audit trail.
- T5: Command handling: authorization, expiry, device ack (accepted/rejected/expired), actual-state confirmation, rate limits/allowlists.
- T6: Attendance adapter skeleton (normalize + dedup + tenant-resolved employee mapping) and gateway skeleton (own identity, encrypted credentials, least-privilege assignment, durable retry queue, health reporting).
- T7: ESP32 firmware skeleton (MQTT over TLS, versioned payloads, watchdog, bounded reconnect/backoff, local safety interlocks/failsafe).

## Acceptance criteria and verification commands

M5 exit criteria: per-device auth/ACL; duplicate telemetry/event handling; command expiry/acknowledgement; attendance normalization/deduplication; device loss does not defeat local safety.

Existing verification commands (from CI):

- `ruff check backend`
- `python -m compileall -q backend`
- `python backend/manage.py check`
- `python backend/manage.py makemigrations --check --dry-run`
- `python backend/manage.py migrate --noinput`
- `pytest -c backend/pytest.ini backend/platform_core/tests backend/webapp/test_webapp.py`
- `docker compose config --quiet`

Proposed new M5 checks: device auth/ACL negative tests (cross-tenant device access denied), duplicate telemetry dedup test, stale command expiry test, command ack (accepted/rejected/expired) test, attendance dedup test, ESP32 firmware build (toolchain TBD).

## Decisions and open questions

Decisions (repo-grounded only):

- Treated the recovered task as the M5 readiness audit; produced the report only.
- Used only repository evidence; no imports from other projects.

Open questions:

- Device registry model and placement (platform_core vs. new integrations app).
- ESP32 toolchain choice (PlatformIO/Arduino/ESP-IDF).
- Telemetry volume design (TimescaleDB vs partitioning); MQTT broker choice (EMQX vs Mosquitto).
- Attendance dedup key choice (vendor event ID vs stable derived key).

## Migrations, deployment, rollback

- Migrations: none to create (audit only). Future device/telemetry/command/attendance models need migrations; run with trusted owner/migration account; runtime role must not gain table ownership.
- Deployment: mosquitto config currently insecure (anonymous) and must not be deployed as-is; production TLS + per-device auth/ACL profile required before any M5 device connection.
- Rollback: no changes; no rollback needed.

## Branch and commit references

- Branch under work: dedicated audit branch (not merged to `main`). No commit yet at audit time.
