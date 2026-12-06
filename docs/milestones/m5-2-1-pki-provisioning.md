# M5.2.1 — PKI and Device Provisioning Implementation Plan

**Status:** Staged direction approved by the Product Owner; this plan is documentation only. Engineering validation and Lead Architect review remain; production deployment requires separate explicit approval.
**Base:** M5.1 Device Identity & Registry on `main`.
**Depends on:** M5.1 registry, credential, lifecycle, assignment and audit boundaries; M2 transactional outbox; completed M5.2.0 Mosquitto POC.
**Architecture:** [PKI and Device Provisioning](../architecture/device-provisioning.md). **Decision record:** [ADR-019](../architecture/adr/0019-device-pki-trust-boundary.md), still Proposed.

This plan is a phased, independently testable roadmap. It does not create a CA, production credentials, production enrollment APIs, firmware, or infrastructure. `step-ca` is the primary isolated POC candidate; HashiCorp Vault PKI is the comparison candidate. Neither is selected as the production CA.

## Product Owner-approved direction

- **Initial device target:** ESP32-WROOM-32U, with exact chip revision and ESP-IDF interoperability to be verified before production use.
- **Device identity and key:** one unique cryptographic identity per device; the device generates its own ECDSA P-256 private key locally, which never leaves the device. Generate a CSR locally.
- **Enrollment:** operator-mediated, one-time token valid for 15 minutes, single-use, and bound to the immutable Registry device ID plus current tenant assignment. Store only a token hash on the backend. Provision locally over BLE using ESP-IDF Security 2 (SRP6a and AES-256-GCM) and a unique per-device Proof of Possession (PoP) with at least 128 bits of entropy. A trusted provisioning/manufacturing process creates the PoP QR label; never reuse a PoP between devices.
- **Key storage and hardening:** store the locally generated device private key in encrypted NVS. Flash Encryption and Secure Boot are production hardening requirements. Do not claim a dedicated secure element or guaranteed non-exportable TLS key on ESP32-WROOM-32U.
- **PKI:** proposed hierarchy is an offline Root CA and online Intermediate CA. Evaluate HSM/PKCS#11 for the Intermediate signing key where feasible. Encrypted software key storage is permitted only for an isolated POC, with its limitations documented.
- **Certificate profile target:** CN is the immutable Device Registry UUID; SAN URI is `urn:supa:device:{device_id}`; ECDSA P-256; EKU `clientAuth`; 90-day validity; begin renewal 30 days before expiry. Rotate with a new private key and keep the old valid credential until the new certificate is verified and activated.
- **Revocation target:** no more than 60 seconds from a committed Registry security-state change to effective broker denial, including existing MQTT sessions. This is a target, not a demonstrated guarantee. Registry remains the authorization source of truth; lifecycle, credential, and assignment mutations must produce durable transactional outbox invalidation events. Broker adapters and reconcilers fail closed.

## Phased implementation roadmap

### Phase A — First secure device POC

Use isolated synthetic identities and a disposable test CA only. No production CA, production secrets, or production tenant devices.

- Build the isolated BLE provisioning flow using ESP-IDF Security 2 (SRP6a and AES-256-GCM), the operator-mediated 15-minute one-time enrollment token, and per-device PoP.
- Validate trusted QR-label creation, confidential label custody, and PoP/device recovery; prove PoP uniqueness and at least 128 bits of entropy without exposing or reusing it.
- Generate an ECDSA P-256 private key and CSR on the ESP32-WROOM-32U; store the private key in encrypted NVS and verify the private key never leaves the device.
- Issue a POC certificate using `step-ca` as the primary candidate. Compare the required POC capabilities and tradeoffs with HashiCorp Vault PKI. This comparison must not select a final production CA.
- Run physical interoperability tests on the exact ESP32-WROOM-32U/chip revision and ESP-IDF version: BLE provisioning, Security 2, PoP, CSR creation, certificate profile, and basic mTLS connection to an isolated Mosquitto broker.
- Record what the POC does not prove, including Registry-backed authorization, production key custody, live CRL reload, and established-session termination.

**Phase A exit:** an isolated, reproducible lab demonstration passes negative and positive tests on physical target hardware; secrets and generated keys are disposable; compatibility gaps are documented. A successful POC is not production authorization.

### Phase B — Registry-backed enrollment and issuance

- Implement enrollment authorization bound to one eligible Registry device and its current tenant assignment. Enforce token expiry (15 minutes), single use, replay protection, and device/assignment binding; persist only a cryptographic hash of the token.
- Validate device lifecycle and active assignment when authorizing enrollment and again before binding an issued certificate. Tenant-provided identity or assignment claims are never authority.
- Persist a durable issuance intent before any external issuer call. Use one stable idempotency key bound to a canonical request digest, immutable device ID, assignment snapshot, CSR/public key, and approved certificate profile.
- Implement a broker-neutral external issuer adapter and lookup/reconciliation contract. Repeated authorized requests resolve to the same intent. A changed digest with the same key is rejected.
- Treat timeout/lost response as `outcome_unknown`. Query the issuer by stable operation ID; never blindly retry an unknown result. An issuer without native idempotency requires a durable adapter ledger and an authoritative terminal “not issued” result or fence before retry. Transient `not found` or in-progress results are not retryable.
- Verify the actual returned certificate and derive its serial, issuer, validity, CN/SAN identity, and SHA-256 fingerprint. Bind these values to the exact authorized pending `DeviceCredential`; no caller-supplied metadata alone is accepted. Issued-but-unbound certificates remain unauthorized and are quarantined/reconciled or revoked.
- Record correlated audit events and fail closed on unavailable Registry, verifier, issuer, or database. Preserve the PostgreSQL/external-issuer transaction boundary: an external CA call is never part of a claimed atomic database transaction.

**Phase B exit:** automated tests prove exact device/assignment binding, token replay rejection, issuance idempotency and lost-response reconciliation, certificate-derived binding, audit completeness, and deny-by-default behavior.

### Phase C — MQTT authorization and revocation

- Add durable transactional outbox invalidation events for lifecycle, credential, and assignment mutations. Registry state remains authoritative; do not change M5.1 lifecycle semantics.
- Implement a broker-neutral authorization projection, adapter, and reconciler. Re-read current Registry state; treat events as invalidation hints; use monotonic revisions to prevent stale allow-state resurrection.
- Publish/reconcile ACL and CRL or the approved revocation material atomically from complete state. Partial generation, stale projection, event loss, broker/projector outage, or unverifiable identity must fail closed.
- Terminate already-established MQTT sessions, not only reject new TLS handshakes or remove ACL entries. Prove affected sessions are actively disconnected within the target; ACL reload that merely blocks topic delivery is insufficient evidence of termination.
- Measure the full end-to-end interval from committed Registry lifecycle/credential/assignment mutation to effective broker denial, including an existing session. Demonstrate the maximum 60-second target under explicitly recorded topology, load, and test conditions; exercise broker/projector restarts and outage/recovery paths.
- Retain the M5.2.0 evidence boundary: ACL reload stopped delivery to an existing subscription in the POC, but did not prove TCP-session termination; CRL rejection was tested on new connections after broker restart, not live CRL reload.

**Phase C exit:** positive and negative integration tests demonstrate Registry-derived authorization, durable event/reconciliation behavior, fail-closed outages, active termination of established sessions, and measured propagation at or below 60 seconds under the approved test conditions. Do not claim the target is met until these results exist; report any gap for an architecture decision rather than silently relaxing policy.

### Phase D — Production hardening and readiness

- Define and rehearse offline Root CA operations, Intermediate CA custody, issuance/revocation roles, key ceremony, compromise response, and recovery.
- Evaluate HSM/PKCS#11 use for the Intermediate signing key. Document limits of any isolated POC software-key storage; it is not a production custody approval.
- Validate ESP32-WROOM-32U exact chip revision, ESP-IDF support, encrypted NVS, Flash Encryption, Secure Boot, TLS key handling, firmware update, and device recovery on supported hardware.
- Complete backup/restore, certificate renewal/rotation/revocation, QR/PoP recovery, monitoring, alerting, outage and incident-response runbooks.
- Complete threat review, interoperability verification, penetration/security review, and operational readiness evidence.

**Phase D exit:** security review and runbooks are accepted, hardware and issuer limitations are documented, and explicit separate approval for production CA, secrets, enrollment, rollout, and device population is recorded. This documentation plan itself does not authorize production deployment.

## Issuance failure and reconciliation invariants

These are mandatory across Phase B and later; phase simplification does not weaken them:

1. Commit a unique immutable issuance intent, authorization binding, stable idempotency key, canonical request digest, and audit record before the external issuer call. Do not hold database locks over network calls.
2. Bind the key to the request digest and exact device, assignment snapshot, CSR/public key, and profile. Reuse with a different request is a conflict.
3. Treat timeout, lost response, crash, or database outage after signing as unknown—not as a failed issue. Query by the stable issuer operation reference and recover the original result.
4. Retry only with the same key/digest when issuer idempotency is guaranteed or the issuer has authoritatively closed the earlier operation as not issued (or an equivalent fence prevents late signing). A local ledger or temporary `not found` alone is insufficient.
5. If the result remains ambiguous, quarantine and alert; locate/revoke any possible certificate before authorizing a replacement intent. Never blindly resubmit.
6. Verify certificate chain/profile and derive identity, serial, issuer, validity, and fingerprint from the actual certificate. Bind only to the exact authorized `DeviceCredential`; never activate based on CSR/request metadata.
7. If the certificate cannot be bound, keep it unauthorized and reconcile or revoke it. Local DB binding/audit/outbox work may be atomic in PostgreSQL; PostgreSQL and external CA signing/revocation/broker publication cannot share one atomic transaction.

## Required security and engineering verification

| Area | Required verification |
|---|---|
| Hardware baseline | Exact ESP32-WROOM-32U chip revision and ESP-IDF version; no assumed secure element or non-exportable TLS key; document tested module/SoC variants |
| BLE and PoP | ESP-IDF Security 2 SRP6a/AES-256-GCM interoperability; PoP has at least 128 bits entropy, is unique per device, QR label provenance and custody are trusted, and recovery does not reuse/expose PoP |
| Token | Valid only 15 minutes; single-use and replay-resistant; bound to immutable device ID and current tenant assignment; only token hash stored backend-side; expired/wrong-device/wrong-assignment/replayed token rejected |
| Local key custody | Device generates ECDSA P-256 key locally; CSR proves possession; private key remains on device, stored encrypted in NVS; test extraction boundaries without claiming guaranteed non-exportability |
| Hardware hardening | Validate Flash Encryption and Secure Boot compatibility, provisioning, firmware update, rollback/recovery, and key preservation/erasure behavior on the exact target; required for production |
| Certificate profile | CN UUID, SAN URI `urn:supa:device:{device_id}`, P-256, `clientAuth`, 90-day validity, 30-day renewal start; verify CSR/issuer/Mosquitto interoperability and reject mismatches |
| Registry authorization | No unknown, suspended, released, reassigned, terminal, or tenant-mismatched device can enroll, issue, activate, or retain authorization; recheck assignment/lifecycle at binding and authorization |
| Certificate binding | Parse actual leaf; derive issuer, serial, validity, CN/SAN, fingerprint; bind exact certificate to one device and pending `DeviceCredential`; reject duplicate/mismatched metadata and wrong PoP/key |
| Token/tenant isolation | A tenant or operator cannot use another assignment's token or infer/activate another tenant's credential; Registry assignment is authoritative |
| Issuance idempotency | Same intent/key/digest yields one issuer operation/result; changed digest rejected; duplicate API/worker calls do not create duplicate issuance or active credentials |
| Lost issuer response | Signing completes but response is dropped; reconciliation obtains original certificate and binds once without re-issuing |
| Issuer without native idempotency | Transient not-found/in-progress never triggers retry; retry requires terminal no-issuance or fencing; unavailable guarantee leads to quarantine/operator reconciliation/revocation |
| Database/binding failure | DB unavailable after issue leaves credential unauthorized; binding retry is local and idempotent; mismatched or stale assignment causes quarantine/revocation, never reassignment of the orphan certificate |
| Renewal/rotation | Starts 30 days before expiry; new private key; new credential verified and activated before retiring the old still-valid credential; concurrent/replayed rotations are safe and recovery documented |
| Revocation and sessions | Lifecycle, credential, and assignment mutation commits durable outbox invalidation; projection and reconciliation are idempotent; affected established MQTT sessions are actively terminated within the 60-second target |
| 60-second target | Measure mutation-to-effective-denial end to end under declared topology/load for new and existing sessions; test broker/projector restart, missed events, outage and recovery; report measurements and deviations |
| Fail closed | Registry/issuer/verifier/database/outbox/projector/broker uncertainty denies access; no stale allow refresh, anonymous fallback, partial permissive ACL, or unverified CN-only authorization |
| Audit/secrets | Correlate approval, token consumption, issue/reconcile, verification, activation, rotation, revocation, assignment changes, projection and recovery; never log/private-store raw token, PoP, private keys, or CA keys |

## Existing M5.2.0 evidence and limitations

The [M5.2.0 POC findings](../architecture/mqtt-poc-results.md) report 12/12 broker assertions. They cover mTLS, CN-to-username mapping, ACL isolation/reload (including stopping delivery to an existing subscription), and CRL rejection on a new TLS connection after broker restart. They do **not** prove live CRL reload, TCP-session termination, Registry event propagation, production enrollment, production CA operation, or the 60-second target. Preserve these limits in all phase reports.

## Production approval gates

The Product Owner-approved direction above is not a production approval. Before production use, obtain separate explicit authorization for the selected CA product and operational owner, CA hierarchy/key ceremony and custody, hardware qualification, production token/PoP operations, production secrets/devices, security review, measured 60-second revocation behavior including existing sessions, and rollout/rollback plan. Final CA selection remains open pending the Phase A step-ca/Vault PKI comparison and Lead Architect review.

## Scope exclusions for this documentation task

No CA/issuer, production secrets, enrollment API, firmware, ESP-IDF code, broker deployment, production Compose, Android, or M5.1 implementation is changed. No mandatory new microservice is introduced. Keep Platform Core contracts and application integration broker-neutral; Mosquitto-specific ACL, CRL, and session handling remain behind infrastructure adapters.
