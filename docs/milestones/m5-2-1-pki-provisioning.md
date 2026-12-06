# M5.2.1 — PKI and Device Provisioning Implementation Plan

**Status:** Preparation only; implementation must wait for the explicit approvals listed below.
**Base:** M5.1 Device Identity & Registry on `main`.
**Depends on:** M5.1 registry, credential, lifecycle, assignment and audit boundaries; M2 transactional outbox; completed M5.2.0 Mosquitto POC and its findings now included in `main`.
**Architecture:** [PKI and Device Provisioning](../architecture/device-provisioning.md).

This plan decomposes M5.2.1 into reviewable work. It does not approve a CA product, create a CA, generate production credentials, or deploy infrastructure. PR #11's M5.2.0 POC was squash-merged into `main`; its evidence remains limited to the isolated test scope documented in [M5.2.0 POC findings](../architecture/mqtt-poc-results.md).

## Current baseline and gaps

M5.1 already has `Device`, `DeviceAssignment`, `DeviceCredential`, pending/active/revoked credential states, device lifecycle and assignment safeguards, append-only audit, `DeviceCertificateVerifier`, certificate activation, and transport-principal resolution. Tenant API can attach pending metadata but cannot mint a trusted certificate. Device lifecycle/credential changes currently do not enqueue outbox invalidation events. M5.1 remains authoritative; preserve its semantics and add integration at its service boundaries.

The completed M5.2.0 POC validates Mosquitto mTLS, CN-to-username mapping, per-device/cross-tenant ACL behavior, ACL reload including an existing subscription, and CRL rejection for a new connection after broker restart. Its findings are part of `main` after PR #11's squash merge. It does not validate Registry synchronization, production enrollment, certificate issuance/renewal, hot CRL reload, or production propagation guarantees; see [M5.2.0 POC findings](../architecture/mqtt-poc-results.md).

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
9. Issuer idempotency and lookup/reconciliation capabilities; issuer behavior when a signing response is lost.
10. Production availability, audit retention and incident response objectives.

No production issuer, enrollment endpoint, or production secrets/infrastructure may be implemented until the approvals and security review are recorded. A test adapter may only be introduced with an explicit scoped authorization and synthetic credentials.

## Independently reviewable work items

| ID | Work item | Depends on | Reviewable outcome / acceptance |
|---|---|---|---|
| M5.2.1-A | Approve operating model and threat boundary | Product Owner/Lead Architect decisions | Reviewed ADR amendment or explicit approval record for CA ownership, trust hierarchy, bootstrap, key custody, profile, renewal, revocation bound, issuer recovery guarantees and service boundary; unresolved choices stay open |
| M5.2.1-B | Define broker-neutral enrollment and certificate contracts | A | Versioned contracts for enrollment request/approval, CSR/proof-of-possession, issuance intent/result, lookup/reconciliation, certificate evidence, revoke, renewal and authorization invalidation; no Mosquitto-specific fields in Platform Core contracts |
| M5.2.1-C | Implement durable issuance intent and replay handling | A, B; M2 persistence | Unique immutable issuance ID tied to one authorized device, assignment snapshot and pre-authorized credential target; durable lifecycle state and canonical request digest committed before external call; API retries reuse the same intent; no duplicate intent for the same authorized operation |
| M5.2.1-D | Define Registry eligibility and enrollment authorization | B, C; M5.1 Device API/services | Explicit state/assignment preconditions, approver authorization, one-time/replay-safe enrollment transaction and race handling; tenant admins can register but cannot approve/sign/activate their own trust |
| M5.2.1-E | Implement idempotent issuer adapter and reconciler | A–D | Repeated issuer calls use the same stable idempotency key and request digest; lost responses are queried by issuance ID; no blind retry if issuer outcome is unknown; issuers without native idempotency require a durable adapter ledger plus authoritative lookup that distinguishes terminal no-issuance from in-progress/transient not-found, otherwise operator quarantine/revocation is required |
| M5.2.1-F | Implement trusted certificate parser/verifier boundary | A, B, E | Verify actual leaf/chain/profile and proof-of-possession binding; derive serial/issuer/validity/fingerprint and immutable device identity from verified evidence; reject caller-asserted mismatches; unavailable verifier fails closed |
| M5.2.1-G | Bind verified issuance to M5.1 DeviceCredential | D–F | Re-read current device lifecycle and assignment; bind certificate-derived serial/fingerprint to the exact authorized pending credential target; reject races, duplicates and mismatches; issued-but-unbound certificates remain unauthorized and enter reconciliation/quarantine/revocation |
| M5.2.1-H | Implement audit and transactional invalidation events | B–G; M2 audit/outbox | Enrollment/issuance/verification/activation/rotation/revocation and assignment/lifecycle changes have correlated audit records; Registry mutation and versioned authorization invalidation intent commit atomically; consumers treat events as hints and re-read Registry |
| M5.2.1-I | Implement renewal and rotation | A–H | New key/certificate binds to same registered identity; duplicate/concurrent attempts are safe; bounded overlap follows approved policy; old credential revocation/history is preserved; failed renewal does not extend or resurrect credentials |
| M5.2.1-J | Implement revocation publication and reconciliation boundary | A, H; POC reference | Publish selected revocation material and broker-neutral authorization invalidation; ordering/versioning prevents stale allow resurrection; restart reconciliation and partial publication deny access |
| M5.2.1-K | Security and interoperability test suite | B–J; approved supported device/profile matrix | Automated negative/positive verification below; synthetic keys/certificates only; target-device TLS/CSR interoperability demonstrated before rollout |
| M5.2.1-L | Runbooks and operational readiness | A, H, J, K | Key ceremony/custody, issuance/revocation/recovery, backup/restore, CA outage, unknown issuance outcome, orphan certificate, stale projection, incident, monitoring and rollback procedures reviewed; measurable propagation objective agreed |

These work items can be split into separate PRs. A–D are architecture, contracts and authorization; E–H establish durable issuer/verifier integration; I–J cover lifecycle propagation; K–L validate security and operations. Do not combine a CA product choice, application model rewrite, and broker deployment in one PR.

## Issuance failure and reconciliation contract

The PostgreSQL transaction that records an authorized intent, its stable idempotency key, request digest and audit entry must commit **before** the remote issuer call. Do not hold database transactions or row locks open over issuer network operations. PostgreSQL and CA signing are separate transaction domains; no single atomic commit is available.

At minimum, distinguish these outcomes:

- **Definitive rejection/no issuance:** record a safe failure reason and retry only under the approved same-intent/idempotency policy. For an issuer without native idempotency, absence is retryable only after an authoritative terminal no-issuance result or a fence prevents the original call from completing.
- **Timeout/lost response:** mark or recover as `outcome_unknown`; query the issuer by issuance ID/key. A missing HTTP response is not evidence of failed issuance.
- **Duplicate request:** return/reconcile the same intent and issuer result; reject a different request digest under the same key. Do not create a second active credential for one intent.
- **Issuer says issued:** retrieve the original result, verify its certificate-derived fields, and bind it locally. Do not ask the issuer to sign a new certificate for the same intent.
- **Database unavailable after issue:** leave the certificate unbound and deny broker access. Reconcile from the issuer's stable operation record once PostgreSQL is available.
- **Binding or eligibility failure:** quarantine the issued certificate; if it cannot safely bind to the original authorized target/current assignment, request and track issuer revocation. Do not attach it to another device or tenant.
- **Reconciliation unavailable/ambiguous:** retain an unknown/quarantined deny state, alert and retry lookup; never blindly resubmit. If the issuer cannot provide idempotency or authoritative lookup, require operator reconciliation/revocation before a new intent.

A certificate has no broker access until its actual serial and SHA-256 fingerprint are verified and durably bound to the exact `DeviceCredential`, after which the existing M5.1 credential status, device lifecycle, and active assignment checks still apply. CN alone is insufficient. Local binding, audit and local outbox intent may commit atomically in PostgreSQL; external signing, CA revocation publication and broker projection/reload cannot be included in that transaction. See the detailed proposed state progression in [PKI and Device Provisioning](../architecture/device-provisioning.md).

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
| Issuance idempotency | Repeated API/issuer request with same issuance ID/key and digest returns/reconciles one outcome; changed digest is rejected; no duplicate active credential is created |
| Lost issuer response | Issuer completes signing but response is dropped; retry queries the original issuer operation/result and binds one credential without reissuing |
| Issuer without native idempotency | Adapter ledger and issuer lookup prevent duplicate signing; transient not-found/in-progress is not retryable; if terminal lookup/fencing is unavailable, intent remains quarantined/unknown and no blind retry occurs |
| Issued certificate cannot be bound | Simulated DB outage, fingerprint/serial mismatch, or assignment change leaves cert unauthorized; reconciliation either binds only to the original still-eligible target or requests tracked revocation |
| Reconciliation failure | PKI lookup/Registry/database failure leaves intent in an unknown/quarantined deny state, emits safe alert/audit when available, and never infers no issuance |
| Audit completeness | Approved, denied, issued, verified, activated, renewed, rotated, revoked, released, reassigned, issuance-unknown, orphan/quarantined, projection-failed and reconciled operations have actor/system, device/credential/intent, tenant, correlation, timestamp, outcome/reason; secrets/private keys/one-time tokens absent |
| Fail-closed when PKI unavailable | Enrollment/issuance/verification denies or returns unavailable; no self-signed fallback, active credential, or allow projection is created |
| Fail-closed when Registry/database unavailable | No certificate-to-device or tenant authorization is returned from stale/ambiguous state; no enrollment, renewal or allow-cache extension occurs |
| Fail-closed when event/outbox/projector unavailable | Registry security state remains authoritative and audit is durable; authorization projection is denied/stale-bounded; restart reconciliation converges without stale grants |
| Mosquitto POC behavior (reference) | Keep existing POC tests for mTLS, spoofed username, exact ACL isolation, SIGHUP existing-subscription revocation, and CRL-on-restart; explicitly retain uncovered hot CRL reload and live Registry synchronization as open tests |
| Existing sessions and propagation | Measure mutation-to-ACL/CRL update and existing session effect against approved maximum; no indefinite stale publish/subscribe; test broker and projector restart/replay |
| Secret-handling | API, database, logs, audit, exception traces, support bundles and repository contain no private keys, signing keys, bootstrap secrets or token values |

## M5.2.1 exit criteria

- Product Owner/Lead Architect approvals are recorded for all decisions needed by the implemented slice.
- An eligible registered device can enroll through the approved bootstrap method and receive a valid unique certificate without exporting/storing its private key in SUPA.
- An issuance intent is durable and bound to an authorized device/credential target; retries and lost issuer responses reconcile to one issuance outcome, with no assumed atomic transaction across issuer and PostgreSQL.
- Only the trusted verifier can bind certificate-derived serial/fingerprint and identity to the correct `DeviceCredential`; an issued-but-unbound certificate has no broker access and is reconciled or revoked.
- Lifecycle and active assignment are checked at enrollment, issuance, activation and authorization boundaries; old credentials cannot regain authority after reassignment.
- Renewal, rotation, revocation and failure/recovery behavior meet approved policy and are fully audited.
- PKI/Registry/projection failures fail closed; propagation bound and existing-session behavior are tested and documented.
- Security verification passes; no production deployment or key material is included in the code/test artifacts.

## Out of scope

This plan does not implement or alter Android, ESP32 production firmware, attendance, telemetry, command processing, Mosquitto deployment, production Compose, or M5.1 lifecycle semantics. M5.2.2 deployment, M5.2.3 production broker authorization and the remainder of M5.2 continue as separate work.
