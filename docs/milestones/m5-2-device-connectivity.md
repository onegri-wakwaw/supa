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
- PKI: an independently protected signing/enrollment trust boundary separate from Django, PostgreSQL, and broker; product, implementation, and whether it needs a separate process/service remain open decisions (see Proposed ADR-019).
- Persistence: existing M2 inbox, outbox, idempotency, and append-only audit services.
- Backend: Django modular monolith with separately operated workers where required.
- Security: deny by default, per-device topic permissions, fail-closed authorization.

See [MQTT Broker Architecture](../architecture/mqtt-broker.md), [Device Certificate Provisioning](../architecture/device-provisioning.md), and [M5.2.1 implementation plan](m5-2-1-pki-provisioning.md). The proposed [ADR-019](../architecture/adr/0019-device-pki-trust-boundary.md) is not approved and does not authorize a CA product, production service, or deployment.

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

- Preparation plan: [M5.2.1 implementation and security verification](m5-2-1-pki-provisioning.md).
- Architecture proposal: [PKI and device provisioning](../architecture/device-provisioning.md); [ADR-019](../architecture/adr/0019-device-pki-trust-boundary.md) remains Proposed pending explicit Lead Architect/Product Owner approval.
- Do not begin production implementation until CA/PKI, root/intermediate and custody, bootstrap, device key custody, certificate profile/identity, renewal/rotation, revocation/propagation bound, and service-boundary decisions are approved.
- Preserve M5.1 registry/lifecycle semantics. Tenant registration alone must not authorize issuance; verified certificate metadata must bind to the exact device credential.
- Track a durable issuance intent before calling an external issuer. Use a stable idempotency key and issuer lookup/reconciliation for timeouts or lost responses; do not assume PostgreSQL and CA operations share an atomic transaction or blindly retry an unknown outcome.
- An issued certificate remains unauthorized until its serial and fingerprint are verified and bound to the intended `DeviceCredential`; orphan certificates are quarantined and reconciled or revoked.

**Exit:** a device receives a valid unique certificate without exporting its private key; invalid or unauthorized enrollment is denied; rotation/revocation and fail-closed propagation satisfy approved and tested policies.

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

**Exit:** cross-device and cross-tenant topic access is denied, including on pre-existing sessions after security-critical changes.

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

## Open decisions

- CA product and key custody.
- Enrollment/bootstrap trust model.
- Certificate identity representation and Mosquitto integration mechanism.
- Dynamic Security plugin versus custom authorization plugin/service.
- Revocation propagation bound and active-session invalidation mechanism.
- Message-specific QoS, retained-message, freshness, rate, and size policies.
- Production availability, backup, restore, and capacity targets.
