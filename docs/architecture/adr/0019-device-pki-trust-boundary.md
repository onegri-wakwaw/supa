# ADR-019: Device PKI trust boundary and provisioning direction

- **Status:** Proposed — requires Lead Architect and Product Owner approval; not an accepted implementation decision
- **Date:** 2026-12-06
- **Decision owners:** SUPA Product Owner and Lead Architect
- **Scope:** M5.2.1 PKI, device enrollment, and certificate lifecycle boundary

## Context

M5.1 provides the authoritative Device Registry, assignment history, device lifecycle, `DeviceCredential` metadata, audit persistence, and `DeviceCertificateVerifier` boundary. It does not implement a CA, bootstrap trust, issuance, or enrollment.

M5.2.0 Mosquitto POC findings and its isolated test harness are included in `main` following PR #11's squash merge. The POC validates selected broker behavior but not Registry synchronization, production PKI, enrollment, renewal, or live CRL reload; see [M5.2.0 POC findings](../mqtt-poc-results.md). ADR-018 selects self-hosted Mosquitto, not a CA or PKI product.

## Proposed direction — approval required

Adopt a **narrow, independently operated PKI issuer/verifier trust boundary** separate from Django, PostgreSQL, and the MQTT broker. The Device Registry remains the system of record for device identity, credential status, lifecycle, and current tenant assignment. Trusted enrollment approval must reference an eligible registered device and current assignment. The verifier derives certificate serial, issuer, validity, and SHA-256 fingerprint from the actual certificate and binds them to one `DeviceCredential` and immutable device identity.

Keep Platform Core integration broker-neutral. A broker adapter may derive Mosquitto ACL state from current Registry authorization, but CN/username, topic, payload, or cached broker state alone is never authoritative. Registry and audit state changes that invalidate authorization should be transactionally coupled to an outbox invalidation event; projectors re-read authoritative current state and fail closed on unavailable or stale authorization.

This is a boundary recommendation, not a requirement for a new microservice. The deployment form may be a separately protected service or an existing controlled PKI capability; approval is required before implementation.

Certificate issuance must be tracked by a durable, uniquely identified intent bound to an approved device, assignment and credential target. Calls to an external issuer occur outside PostgreSQL transactions and must use stable idempotency plus lookup/reconciliation. A lost response is an unknown outcome, not proof of failure. If the issuer has no native idempotency, an adapter needs a durable ledger and authoritative issuer-side reconciliation before retry; a transient not-found is not proof that an in-flight request cannot still sign. Retry requires issuer-side idempotency or a terminal no-issuance result/fence; otherwise uncertain operations must be quarantined for reconciliation/revocation rather than blindly resubmitted. Issued-but-unbound certificates remain unauthorized and must be reconciled or revoked. No single atomic transaction across PostgreSQL and an external CA is assumed.

## Decisions deliberately left open

This proposal does **not** choose or approve:

1. CA product or implementation.
2. Root/intermediate CA hierarchy, signing-key custody, backup, recovery, or ceremony.
3. Device bootstrap trust, enrollment authentication/delivery, approver roles, or recovery process.
4. Device key-generation and custody strategy or hardware-root-of-trust requirement.
5. Certificate profile, exact SAN/CN representation, algorithms/extensions, or validity period.
6. Renewal window, rotation overlap, rollback, or old credential retirement policy.
7. Revocation publication/propagation mechanism, maximum latency, outage behavior, or existing-session termination guarantee.
8. Whether a dedicated provisioning service/process is required.

These choices require Product Owner and Lead Architect review informed by device capabilities, operating model, and the comparison in [PKI and Device Provisioning Architecture](../device-provisioning.md).

## Alternatives considered for this proposal

- **PKI capability already operated within a secrets platform:** reasonable if such a governed self-hosted platform already exists; introducing one solely for this work is not assumed.
- **Dedicated maintained self-hosted PKI service:** preferred recommendation when no existing suitable capability exists and an accountable operations owner is approved; product and topology remain open.
- **Hardware security appliance / offline root with online intermediate:** stronger key separation potential but substantial staffing, recovery, procurement, and operational cost; suitability depends on scale and owner capability.
- **External managed CA:** lower infrastructure burden, but transfers trust/key operations to a provider and conflicts with a strict self-hosted boundary unless that constraint is explicitly changed.
- **Custom signing logic inside Django:** not recommended because it combines application compromise with CA signing authority and transfers long-term PKI security/maintenance responsibility to the monolith.

The comparison is directional and does not constitute product approval. See the architecture proposal for operational complexity and threat trade-offs.

## Consequences if approved

- No production certificate may be issued based solely on tenant registration or caller-supplied metadata.
- Private keys and CA signing keys remain outside the Registry database, ordinary APIs, application logs, repository, and broker container.
- The actual certificate evidence must be verified before a credential is activated; CN may be an identifier lookup only.
- Device lifecycle and active assignment are checked at enrollment, issuance, activation, and transport authorization. Release/reassignment invalidates old credentials under the existing M5.1 contract.
- Credential/lifecycle/assignment mutations need durable audit and broker-neutral invalidation events. Mosquitto ACL/CRL mechanics remain behind infrastructure adapters.
- PKI, Registry, or projection uncertainty fails closed. Propagation and existing-session guarantees must be approved and tested before production access.
- Issuance intent, issuer idempotency, lost-response reconciliation, and orphan-certificate revocation must be implemented without assuming atomicity across PostgreSQL and the external issuer.
- No new service, model migration, dependency, or infrastructure is authorized by this proposal alone.

## Approval gate

Before implementation, record owner approval of the open decisions above or explicitly narrow a synthetic, isolated test-only scope. Until then, no production CA, enrollment endpoint, certificate issuance, or PKI infrastructure deployment is authorized.

## Related documents

- [ADR-018: Self-hosted Mosquitto](../adr-018-self-hosted-mosquitto.md)
- [PKI and Device Provisioning Architecture](../device-provisioning.md)
- [M5.2.1 implementation and security verification plan](../../milestones/m5-2-1-pki-provisioning.md)
- [M5.1 Device Registry](../device-registry.md)
- [M5.2 Device Connectivity](../../milestones/m5-2-device-connectivity.md)
