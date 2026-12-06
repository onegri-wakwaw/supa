# M5.2 — Device Connectivity & MQTT Infrastructure

**Status:** M5.2.0 is complete (12/12 POC assertions and all five CI jobs passed); its documentation and isolated harness are included in `main` after PR #11's squash merge. M5.2.1 architecture preparation is documented; production implementation has not started and remains approval-gated.
**Depends on:** M5.1 Device Identity & Registry and M2 persistence/integration foundations.

## Goal

Provide secure, tenant-isolated, observable MQTT connectivity for registered devices using self-hosted Eclipse Mosquitto. M5.2 implements transport trust, broker authorization, versioned message contracts, and reliable message ingestion boundaries. It does not implement device-specific business telemetry, actuator behavior, production workflows, or attendance vendor integrations.

## Architecture baseline

- Broker: self-hosted Eclipse Mosquitto 2.x.
- Device transport: MQTT over TLS with mandatory mutual client authentication.
- Identity source: M5.1 Device Registry.
- Tenant binding: current active DeviceAssignment, never a payload claim.
- PKI: an independently protected signing/enrollment trust boundary separate from Django, PostgreSQL, and broker. `step-ca` is the primary isolated POC candidate and Vault PKI the comparison; final production CA/operator, implementation, and whether a separate process/service is appropriate remain open (see Proposed ADR-019).
- Persistence: existing M2 inbox, outbox, idempotency, and append-only audit services.
- Backend: Django modular monolith with separately operated workers where required.
- Security: deny by default, per-device topic permissions, fail-closed authorization.

See [MQTT Broker Architecture](../architecture/mqtt-broker.md), [Device Certificate Provisioning](../architecture/device-provisioning.md), and [M5.2.1 implementation plan](m5-2-1-pki-provisioning.md). [ADR-019](../architecture/adr/0019-device-pki-trust-boundary.md) remains Proposed pending Lead Architect review; it records approved staged direction but does not select a final production CA or authorize production services/deployment.

## Submilestones and exit criteria

### M5.2.0 — Architecture and technical proof of concept

- Record the self-hosted Mosquitto decision in ADR-018.
- Run the isolated broker POC in `infrastructure/mqtt/poc/` against the pinned Mosquitto 2.1.4 image.
- Demonstrate mandatory mTLS, rejection of missing/untrusted/expired/revoked certificates, CN-to-username mapping, and resistance to CONNECT username spoofing.
- Demonstrate per-device/per-tenant publish and subscribe isolation, including cross-device denial and least-privilege backend publisher behavior.
- Demonstrate CRL rejection for a new connection and ACL reload against an already-established subscription; the POC showed revoked topic permissions stop delivery without necessarily disconnecting the session.
- Evaluate the ACL-file plugin against the current policy needs and record Dynamic Security as an alternative; no CA product is selected.
- Defer Registry outage, real lifecycle-event synchronization, and reassignment enforcement to M5.2.3, where Registry integration exists.

**Exit — achieved:** the reproducible POC passed 12/12 security assertions and all five CI jobs; findings and limits are documented in [M5.2.0 POC results](../architecture/mqtt-poc-results.md) and [ADR-018](../architecture/adr-018-self-hosted-mosquitto.md). No production device access is enabled by the POC. It does not prove production issuance, Registry synchronization, hot CRL reload, or a bounded end-to-end revocation SLA.

### M5.2.1 — PKI and device provisioning

- Follow the independently testable [Phase A–D implementation plan](m5-2-1-pki-provisioning.md); architecture detail is in [PKI and device provisioning](../architecture/device-provisioning.md).
- ADR-019 remains **Proposed** pending Lead Architect review. The Product Owner-approved direction sets ESP32-WROOM-32U as the initial target, local ECDSA P-256 key generation, BLE Security 2/unique PoP, one-time 15-minute token, proposed offline Root/online Intermediate hierarchy, target certificate profile, and 60-second revocation target. Exact hardware support and actual enforcement remain unverified.
- `step-ca` is the primary isolated POC candidate and HashiCorp Vault PKI the comparison candidate; final production CA selection remains open. Production deployment requires separate explicit approval.
- Keep M5.1 Registry/lifecycle semantics. Enrollment token must be single-use and bound to immutable device identity plus current assignment; store only its hash. Tenant registration alone never authorizes issuance.
- Preserve durable issuance intent, canonical request digest, stable idempotency key, lost-response reconciliation, no blind retry for unknown issuer outcomes, and certificate-derived serial/fingerprint binding to the exact `DeviceCredential`.
- Registry lifecycle, credential, and assignment changes must emit durable transactional outbox invalidations. Broker-neutral projection/reconciliation must fail closed and terminate affected existing sessions within the measured 60-second target; M5.2.0 did not prove hot CRL reload or active-session termination.

**Exit:** phase acceptance criteria pass using test-only credentials/hardware where appropriate; unique keys remain on-device; issuance, Registry binding, authorization, rotation, and revocation are verified; active-session termination within the 60-second target is measured rather than assumed. Production use requires a separate approval gate.

### M5.2.2 — Secure Mosquitto deployment

- Configure TLS listener and mandatory client certificate validation.
- Separate development, CI, staging, and production configuration and trust.
- Secure secrets, plugin configuration, persistence, and management access.
- Add health checks and operational metrics.

**Exit:** unauthenticated and invalid-certificate clients cannot connect; no production anonymous listener exists.

### M5.2.3 — Device principal and topic authorization

- Map authenticated certificate identity to one Device Registry principal.
- Resolve current tenant from active assignment.
- Implement publish/subscribe ACLs per device and message type.
- Propagate credential revocation, lifecycle changes, release, and reassignment to broker authorization.
- Restrict backend publisher/subscriber identities independently.

**Exit:** cross-device and cross-tenant topic access is denied, and affected pre-existing sessions are terminated after security-critical changes within the approved 60-second target.

### M5.2.4 — MQTT messaging contract

- Define versioned envelope and schema evolution policy.
- Define message ID, device ID, tenant binding, boot/session ID, sequence, UTC occurrence timestamp, correlation/causation metadata, and payload.
- Define freshness, clock-drift, out-of-order, payload-size, rate, QoS, and retained-message policy by message type.

**Exit:** contract schemas and compatibility tests are published; topic and envelope identity are cross-checked against the authenticated principal.

### M5.2.5 — Ingestion and reliability

- Implement restart-safe MQTT subscriber worker.
- Validate principal, topic, schema, freshness, and message identity.
- Persist inbound messages through M2 inbox/idempotency before domain side effects.
- Define retry, poison-message, and dead-letter/reconciliation behavior.
- Establish validated tenant/service context for background processing.

**Exit:** duplicate deliveries do not duplicate effects; stale, malformed, mismatched, and unauthorized messages are rejected or quarantined with an auditable reason.

### M5.2.6 — Audit and observability

- Record connection and authentication outcomes.
- Record authorization denials and certificate lifecycle changes.
- Expose broker/worker health, connection count, processing lag, duplicate rate, freshness failures, and command delivery/acknowledgement metrics when command publishing is introduced.
- Correlate events across device, broker, worker, and platform without logging secrets or unrestricted raw payloads.

**Exit:** operational failures can be diagnosed from correlated structured logs, metrics, and audit records.

### M5.2.7 — Security and reliability verification

- Test missing, untrusted, expired, revoked, mismatched, and rotated certificates.
- Test cross-tenant and cross-device publish/subscribe attempts.
- Test assignment release/reassignment and lifecycle invalidation.
- Test duplicate, stale, out-of-order, malformed, oversized, and replayed messages.
- Test reconnect, broker restart, worker restart, temporary database/registry outage, and network partition.
- Test bounded load and connection concurrency against an agreed target.

**Exit:** all required positive and negative tests pass; security review confirms fail-closed behavior and documented operational limits.

## Explicit exclusions

M5.2 does not deliver:
- ESP32 production firmware or device-specific sensor drivers;
- telemetry domain models, dashboards, alert rules, or analytics;
- actuator control policy and physical safety logic;
- attendance vendor adapters or attendance gateway;
- production high-availability clustering before operational requirements are agreed;
- an exactly-once transport guarantee.

Command transport contracts may be prepared, but complete command lifecycle and actuator behavior require their own domain scope and safety review.

## Cross-cutting acceptance criteria

- No device identity is trusted solely from a topic or payload.
- Tenant assignment is derived from the authenticated principal and current registry state.
- No tenant can read or publish another tenant's device messages.
- Every inbound message has stable deduplication identity and explicit freshness semantics.
- Every security-sensitive transition is auditable.
- Existing M1/M2 RLS and runtime-role boundaries remain intact.
- Local development may use isolated test credentials; production must never allow anonymous device connections.
- CI verifies broker configuration and automated security/integration tests.
- Documentation, runbooks, and rollback behavior are reviewed before production deployment.

## Remaining decisions and engineering validation

- Final production CA product/operator after the `step-ca` / Vault PKI POC comparison; Root/Intermediate key ceremony, HSM/PKCS#11 feasibility, backup and recovery.
- Exact ESP32-WROOM-32U chip revision, ESP-IDF Security 2 and ECDSA/TLS interoperability, encrypted NVS, Flash Encryption, Secure Boot, firmware update, and recovery behavior.
- Trusted PoP QR manufacturing/provisioning, PoP replacement and recovery, and operational handling of token/PoP secrets.
- Mosquitto authorization adapter/reconciler implementation and measured <=60-second revocation behavior for existing sessions; live CRL reload and session termination remain unproven.
- Dynamic Security plugin versus ACL-file/custom authorization integration, and message-specific QoS, retained-message, freshness, rate, and size policies.
- Production availability, backup/restore, incident response, rollout, and rollback targets.
