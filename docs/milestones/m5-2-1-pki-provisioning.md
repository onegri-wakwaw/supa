# M5.2.1 — PKI and Device Provisioning Implementation Plan

**Status:** Preparation only; implementation must wait for the explicit approvals listed below.
**Base:** M5.1 Device Identity & Registry on `main`.
**Depends on:** M5.1 registry, credential, lifecycle, assignment and audit boundaries; M2 transactional outbox; M5.2.0 Mosquitto POC on open, unmerged PR #11 (reference only).
**Architecture:** [PKI and Device Provisioning](../architecture/device-provisioning.md).

This plan decomposes M5.2.1 into reviewable work. It does not approve a CA product, create a CA, generate production credentials, deploy infrastructure, or make PR #11 part of `main`.

## Current baseline and gaps

M5.1 already has `Device`, `DeviceAssignment`, `DeviceCredential`, pending/active/revoked credential states, device lifecycle and assignment safeguards, append-only audit, `DeviceCertificateVerifier`, certificate activation, and transport-principal resolution. Tenant API can attach pending metadata but cannot mint a trusted certificate. Device lifecycle/credential changes currently do not enqueue outbox invalidation events. M5.1 remains authoritative; preserve its semantics and add integration at its service boundaries.

PR #11 POC evidence validates Mosquitto mTLS, CN-to-username, per-device/cross-tenant ACL behavior, ACL reload including an existing subscription, and CRL rejection for a new connection after broker restart. The PR remains open and unmerged. It does not validate Registry synchronization, production enrollment, certificate issuance/renewal, hot CRL reload, or production propagation guarantees.

## Approval gate before implementation

The Product Owner and Lead Architect must explicitly resolve (or approve bounded decisions for an initial test-only slice):

1. PKI implementation/product and accountable operator.
2. Root/intermediate hierarchy, signing-key custody, backup, recovery and compromise procedure.
3. Bootstrap trust and enrollment authentication/delivery, including operator approval and recovery roles.
4. Device key generation/custody and supported hardware variants.
5. Certificate profile and identity representation; whether the POC CN UUID is adopted.
6. Renewal lead time, overlap, revocation and rollback policies.
7. Revocation distribution/propagation target and treatment of established sessions during outage.
8. Whether PKI/enrollment needs a dedicated service/process or an independently protected capability in current deployment.
9. Production availability, audit retention and incident response objectives.

No production issuer, enrollment endpoint, or production secrets/infrastructure may be implemented until the approvals and security review are recorded. A test adapter may only be introduced with an explicit scoped authorization and synthetic credentials.

## Independently reviewable work items

| ID | Work item | Depends on | Reviewable outcome / acceptance |
|---|---|---|---|
| M5.2.1-A | Approve operating model and threat boundary | Product Owner/Lead Architect decisions | Reviewed ADR amendment or explicit approval record for CA ownership, trust hierarchy, bootstrap, key custody, profile, renewal, revocation bound and service boundary; unresolved choices stay marked open |
| M5.2.1-B | Define broker-neutral enrollment and certificate contracts | A | Versioned internal contracts for enrollment request/approval, CSR/proof-of-possession, issuance result, certificate evidence, revoke, renewal and authorization invalidation; no Mosquitto-specific fields in Platform Core contracts |
| M5.2.1-C | Define Registry eligibility and enrollment authorization | B; M5.1 Device API/services | Explicit state/assignment preconditions, approver authorization, one-time/replay-safe enrollment transaction and race handling; tenant admins can register but cannot approve/sign/activate their own trust |
| M5.2.1-D | Implement a trusted certificate parser/verifier adapter boundary | A, B | Verify actual leaf/chain/profile and proof-of-possession binding; derive serial/issuer/validity/fingerprint and immutable device identity from verified evidence; reject caller-asserted mismatches; unavailable verifier fails closed |
| M5.2.1-E | Bind verified issuance to M5.1 DeviceCredential | C, D | Create/activate only for eligible registered device and current assignment; unique serial/fingerprint constraints enforced; no private-key or signing-key fields/data reach Django persistence/API/logging |
| M5.2.1-F | Implement audit and transactional invalidation events | B, C, E; M2 audit/outbox | Enrollment/issuance/verification/activation/rotation/revocation and assignment/lifecycle changes have correlated audit entries; state mutation and versioned authorization invalidation intent commit atomically; consumers treat event as hint and re-read Registry |
| M5.2.1-G | Implement renewal and rotation | A–F | New key/certificate binds to same registered identity; duplicate/concurrent attempts are safe; bounded overlap follows approved policy; old credential revocation/history is preserved; failed renewal does not extend or resurrect credentials |
| M5.2.1-H | Implement revocation publication and reconciliation boundary | A, F; POC reference | Publish selected revocation material and broker-neutral authorization invalidation; ordering/versioning prevents stale allow resurrection; restart reconciliation and partial failure deny access |
| M5.2.1-I | Security and interoperability test suite | B–H; approved supported device/profile matrix | Automated negative/positive verification below; synthetic keys/certificates only; target-device TLS/CSR interoperability demonstrated before rollout |
| M5.2.1-J | Runbooks and operational readiness | A, F, H, I | Key ceremony/custody, issuance/revocation/recovery, backup/restore, CA outage, stale projection, incident, monitoring and rollback procedures reviewed; measurable propagation objective agreed |

These work items can be split into separate PRs. A–C are architecture/contracts; D–F build trust integration; G–H lifecycle propagation; I–J validate operational readiness. Avoid a cross-cutting PR that combines a CA product choice, application model rewrite, and broker deployment.

## Required security verification plan

Tests use isolated services and synthetic disposable test certificates only; private keys are never committed or written to production stores. Every denial should assert both the response and the absence of an active credential/authorization projection as applicable.

| Scenario | Required assertion |
|---|---|
| Unregistered device enrollment | Unknown device ID, forged UUID/CN/SAN, or absent Registry record is rejected; no issuance, `DeviceCredential`, or allow projection is created |
| Unauthorized certificate issuance | Tenant Admin, anonymous caller, wrong platform role, expired/replayed enrollment authorization, or unauthorized operator cannot invoke signer/approval; denial is audited without leaking secrets |
| Tenant isolation | Enrollment/credential lookup from another tenant cannot read/issue/activate or infer target credential; tenant selector cannot override assignment |
| Credential-to-device fingerprint/serial binding | Actual leaf certificate SHA-256 fingerprint, serial, issuer and identity must match exactly one `DeviceCredential` and its `Device`; metadata spoof, duplicate fingerprint/issuer-serial, wrong key proof, and certificate for another device are rejected |
| Certificate chain/profile | Missing/untrusted issuer, wrong EKU/key usage, invalid profile/critical extension, unsupported key, not-yet-valid, expired, or malformed leaf is rejected (exact profile values remain approval-gated) |
| Suspended device | Active/valid cert on `suspended` device cannot enroll, activate, reconnect, or retain broker topic authorization; reactivation follows existing M5.1 rules |
| Revoked credential | Revoked status/time, CRL/selected revocation source, or stale revoked projection blocks new connections and message authorization; revocation audit exists |
| Reassigned device with old credential | Release/reassignment revokes the old credential and old tenant authorization; old credential cannot be used for destination tenant or old tenant; new assignment requires new credential |
| Revoked/retired device | Terminal lifecycle cannot obtain/activate credential or regain projection; existing lifecycle contract remains unchanged |
| Expired certificate | Reject immediately at validity boundary within approved clock skew; no grace period or implicit extension; alert/audit policy exercised |
| Renewal/rotation | New key proves possession; duplicate/replayed requests do not create duplicate credentials; overlap duration follows approved policy; old credential retires only under defined switch condition; failed rotation leaves no unauthorized stale grant |
| Audit completeness | Approved, denied, issued, verified, activated, renewed, rotated, revoked, released, reassigned, projection-failed and reconciled operations have actor/system, device/credential, tenant, correlation, timestamp, outcome/reason; secrets/private keys/one-time tokens absent |
| Fail-closed when PKI unavailable | Enrollment/issuance/verification denies or returns unavailable; no self-signed fallback, active credential, or allow projection is created |
| Fail-closed when Registry/database unavailable | No certificate-to-device or tenant authorization is returned from stale/ambiguous state; no enrollment, renewal or allow-cache extension occurs |
| Fail-closed when event/outbox/projector unavailable | Registry security state remains authoritative and audit is durable; authorization projection is denied/stale-bounded; restart reconciliation converges without stale grants |
| Mosquitto POC behavior (reference) | Keep existing POC tests for mTLS, spoofed username, exact ACL isolation, SIGHUP existing-subscription revocation, and CRL-on-restart; explicitly retain uncovered hot CRL reload and live Registry synchronization as open tests |
| Existing sessions and propagation | Measure mutation-to-ACL/CRL update and existing session effect against approved maximum; no indefinite stale publish/subscribe; test broker and projector restart/replay |
| Secret-handling | API, database, logs, audit, exception traces, support bundles and repository contain no private keys, signing keys, bootstrap secrets or token values |

## M5.2.1 exit criteria

- Product Owner/Lead Architect approvals are recorded for all decisions needed by the implemented slice.
- An eligible registered device can enroll through the approved bootstrap method and receive a unique certificate without exporting/storing its private key in SUPA.
- Only the trusted verifier can bind certificate-derived serial/fingerprint and identity to the correct `DeviceCredential`.
- Lifecycle and active assignment are checked at enrollment, issuance, activation and authorization boundaries; old credentials cannot regain authority after reassignment.
- Renewal, rotation, revocation and failure/recovery behavior meet approved policy and are fully audited.
- PKI/Registry/projection failures fail closed; propagation bound and existing-session behavior are tested and documented.
- Security verification passes; no production deployment or key material is included in the code/test artifacts.

## Out of scope

This plan does not implement or alter Android, ESP32 production firmware, attendance, telemetry, command processing, Mosquitto deployment, production Compose, or M5.1 lifecycle semantics. M5.2.2 deployment, M5.2.3 production broker authorization and the remainder of M5.2 continue as separate work.
