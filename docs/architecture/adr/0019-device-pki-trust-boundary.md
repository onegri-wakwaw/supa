# ADR-019: Device PKI trust boundary and provisioning direction

- **Status:** Proposed — records Product Owner-approved staged direction; pending Lead Architect review and not an accepted production architecture
- **Date:** 2026-12-06
- **Decision owners:** SUPA Product Owner and Lead Architect
- **Scope:** M5.2.1 PKI, device enrollment, and certificate lifecycle boundary

## Context

M5.1 provides the authoritative Device Registry, assignment history, device lifecycle, `DeviceCredential` metadata, audit persistence, and `DeviceCertificateVerifier` boundary. It does not implement a CA, bootstrap trust, issuance, or enrollment.

M5.2.0 Mosquitto POC findings and its isolated test harness are included in `main` following PR #11's squash merge. The POC validates selected broker behavior but not Registry synchronization, production PKI, enrollment, renewal, live CRL reload, or established-session termination; see [M5.2.0 POC findings](../mqtt-poc-results.md). ADR-018 selects self-hosted Mosquitto, not a CA or PKI product.

The Product Owner has approved the staged policy and POC direction below. ADR-019 remains **Proposed** pending Lead Architect review. These approvals do not choose the final production CA or authorize production implementation/deployment.

## Product Owner-approved staged direction

### Hardware and device identity

- Initial physical target: ESP32-WROOM-32U. This is a target to validate, not a claim about untested chip revisions or capabilities.
- Every device has a unique cryptographic identity. Each device generates its own ECDSA P-256 private key locally; the private key never leaves the device.
- Store the locally generated key in encrypted NVS. Do not claim this module has a dedicated secure element or guarantees non-exportable TLS private keys.
- Flash Encryption and Secure Boot are required for production hardening. Their compatibility, provisioning, firmware update, and recovery behavior require exact-hardware validation.

### Enrollment

- Use operator-mediated, single-use enrollment authorization valid for 15 minutes and bound to both immutable Device Registry identity and current tenant assignment. Store only the token hash on the backend.
- Provision locally over BLE with ESP-IDF Security 2 using SRP6a and AES-256-GCM.
- Require unique per-device Proof of Possession (PoP) with at least 128 bits of entropy. A trusted provisioning/manufacturing process creates a QR label for that device's PoP. Never share a PoP across devices.
- Generate the key and CSR on the device and prove possession during enrollment. Tokens and PoPs are not logged or placed in ordinary audit data.

### PKI and certificate lifecycle

- Proposed hierarchy: offline Root CA and online Intermediate CA. Use HSM/PKCS#11 for the Intermediate signing key where feasible. Encrypted software key storage is allowed only for an isolated POC with documented limitations.
- `step-ca` is the primary **POC candidate**; HashiCorp Vault PKI is the comparison candidate. Compare them in Phase A. Neither is selected as the final production CA.
- Target device certificate profile: CN = immutable Device Registry UUID; SAN URI = `urn:supa:device:{device_id}`; ECDSA P-256; EKU `clientAuth`; 90-day validity. Begin renewal 30 days before expiry, use a new private key, and retain the old valid credential until the replacement certificate is verified and activated.
- Derive certificate identity, issuer, serial, validity, and SHA-256 fingerprint from the actual verified certificate. Bind it to exactly one authorized device and `DeviceCredential`; CN, SAN, CSR data, or caller metadata alone never authorizes access.

### Revocation and authorization

- Approved target: no more than 60 seconds from a committed Registry lifecycle, credential, or assignment mutation to effective broker denial, including active termination of already-established MQTT sessions. This is an acceptance target, not a proven guarantee.
- Registry remains the authorization source of truth. Such mutations must produce durable transactional outbox invalidation events; the broker-neutral projection, adapter, and reconciler re-read Registry state and fail closed on uncertainty/staleness.
- Mosquitto ACL/CRL/session operations stay behind an infrastructure adapter. The M5.2.0 POC proved ACL reload can stop delivery to an existing subscription but did not prove TCP-session termination; CRL rejection was tested only on a new connection after broker restart. Live CRL reload and active-session termination remain unproven.

## Trust boundary and integration constraints

Adopt a narrow PKI issuer/verifier trust boundary separate from Django, PostgreSQL, and the broker. This is a logical security boundary, **not** a mandate for a new microservice or container; deployment and operating form remain subject to engineering and operations review. Keep Platform Core integration broker-neutral and the Device Registry authoritative for identity, credential state, lifecycle, and current assignment.

Credential/lifecycle/assignment mutations that invalidate access need durable audit and transactional outbox invalidation in the same Registry transaction. Projectors treat events as invalidation hints, re-read current Registry state, order updates so stale events cannot restore permissions, and fail closed on stale or incomplete state. Existing M5.1 services currently do not publish these invalidation events; this is future integration work and must not be represented as already implemented or used to change M5.1 lifecycle semantics in this documentation task.

Issuance uses a durable intent, stable idempotency key, and canonical request digest bound to the authorized device, assignment snapshot, CSR/public key, and profile. Commit the intent before calling an external issuer. PostgreSQL and issuer operations are separate transaction domains: a timeout/lost response is `outcome_unknown`, never proof of failure. Reconcile by stable issuer operation reference; do not blindly retry. If native issuer idempotency is absent, retry requires an authoritative terminal no-issuance result or fencing that prevents a late signing operation. Temporary `not found` is insufficient. Unknown/orphan certificates remain unauthorized and are reconciled or revoked.

## Engineering validation still required

The following are validation items, not reasons to silently alter the approved direction:

1. Verify the exact ESP32-WROOM-32U chip revision, module/SoC variant, supported ESP-IDF release, and ESP-IDF Security 2 SRP6a/AES-256-GCM interoperability.
2. Verify on physical hardware ECDSA P-256 key generation, CSR proof-of-possession, TLS client-authentication, and certificate-profile interoperability.
3. Verify encrypted NVS behavior and limitations; do not infer secure-element backing or non-exportability.
4. Verify Flash Encryption and Secure Boot configuration, provisioning/lockdown, firmware update/rollback, key lifecycle, and recovery behavior on the supported revision.
5. Test trusted PoP QR creation, uniqueness/entropy, BLE provisioning, lost-token recovery, and PoP/device replacement recovery without sharing PoPs.
6. Compare `step-ca` and Vault PKI for isolated issuance, profile controls, issuer idempotency/lookup, revocation output, operational recovery, and HSM/PKCS#11 feasibility. Record evidence before final CA selection.
7. Demonstrate transactional outbox invalidation and end-to-end broker denial, including active termination of existing sessions, within 60 seconds under explicitly defined topology/load; test broker/projector restart, missed events, outages, and recovery.

If hardware or software does not support an approved requirement, document the exact discrepancy and request an explicit architecture decision. Do not silently downgrade crypto, PoP entropy, key custody, session revocation, or the 60-second target.

## Phased implementation direction

1. **Phase A — First secure device POC:** isolated test CA; BLE/Security 2/PoP; one-time token; local ECDSA P-256 key/CSR; step-ca primary candidate compared with Vault PKI; physical ESP32-WROOM-32U interoperability; basic mTLS to isolated Mosquitto. No production CA, secrets, or tenant devices.
2. **Phase B — Registry-backed enrollment and issuance:** eligibility, durable intent, idempotent issuer adapter/reconciliation, certificate-derived credential binding, audit, and fail-closed behavior.
3. **Phase C — MQTT authorization and revocation:** transactional outbox, Registry-backed authorization projection, ACL/CRL publication, outage/restart reconciliation, established-session invalidation, and measured 60-second target.
4. **Phase D — Production hardening:** offline Root CA procedures, Intermediate custody/HSM evaluation, hardware security controls, backup/recovery, rotation/revocation operations, monitoring, incident procedures, and security review.

See the [M5.2.1 implementation plan](../../milestones/m5-2-1-pki-provisioning.md) for phase acceptance criteria and tests.

## Production approval gates

The Product Owner-approved direction is not a production authorization. Production use requires separate explicit approval after Phase A candidate comparison and engineering validation, including final CA product/operator, Root/Intermediate ceremony and key custody, qualified hardware/firmware matrix, production token/PoP operations, measured 60-second revocation behavior for existing sessions, security review, runbooks, and rollout/rollback. No production CA, secrets, enrollment endpoint, or tenant devices are authorized by this ADR alone.

## Related documents

- [ADR-018: Self-hosted Mosquitto](../adr-018-self-hosted-mosquitto.md)
- [PKI and Device Provisioning Architecture](../device-provisioning.md)
- [M5.2.1 implementation and security verification plan](../../milestones/m5-2-1-pki-provisioning.md)
- [M5.1 Device Registry](../device-registry.md)
- [M5.2 Device Connectivity](../../milestones/m5-2-device-connectivity.md)
