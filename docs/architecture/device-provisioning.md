# PKI and Device Provisioning Architecture

**Status:** Product Owner-approved staged M5.2.1 direction; ADR-019 remains Proposed pending Lead Architect review. Engineering/hardware validation and final production CA selection remain open. Nothing here authorizes production deployment.
**Owner:** Platform Core / Device Registry.

## Purpose and scope

Define the security boundaries and target flows for enrolling a registered device, issuing and binding a certificate, renewing or rotating credentials, and propagating revocation to MQTT authorization. This is preparation for implementation, not a production PKI design or deployment.

M5.1 provides the platform-owned `Device` identity, `DeviceAssignment` history, `DeviceCredential` metadata, lifecycle and authorization services, audit persistence, and the `DeviceCertificateVerifier` boundary. The Registry remains the authority for device identity, credential state, lifecycle, and the current tenant assignment. A device identity is not a certificate: a device can have a history of credentials, and a certificate is usable only while its credential and current Registry authorization are valid.

The M5.2.0 POC harness and findings are now included in `main` following PR #11's squash merge. The pinned Mosquitto POC passed 12 security assertions and validated mTLS, CN-to-username mapping, per-device/cross-tenant ACL behavior, ACL reload removing permissions from an existing subscription, and CRL rejection for new connections after broker restart. It remains reference evidence only: it does not implement production PKI, enrollment, Registry synchronization, or live CRL reload. See [M5.2.0 POC findings](mqtt-poc-results.md) for scope, CI evidence, and limitations.

## Non-negotiable security invariants

1. Each physical device has a distinct cryptographic identity and unique key pair. Never use shared fleet credentials.
2. Each device generates its ECDSA P-256 private key locally; it never leaves the device and is stored in encrypted NVS. Never send it to PostgreSQL, APIs, logs, repository, application-data backups, support bundles, or the issuer. Do not claim ESP32-WROOM-32U has a dedicated secure element or guaranteed non-exportable TLS key. Flash Encryption and Secure Boot are production hardening requirements, subject to exact-hardware validation.
3. Tenant device registration does not authorize certificate issuance. A tenant administrator cannot mint, sign, or self-approve a trusted credential.
4. Issuance requires a single-use, 15-minute operator-mediated enrollment token bound to an existing eligible `Device` and its current active `DeviceAssignment`; store only the token hash on the backend. Device-supplied tenant claims are not authority.
5. The trusted verifier derives serial number, issuer identity/reference, validity, and SHA-256 certificate fingerprint from the certificate it verifies. It binds that evidence to exactly one `DeviceCredential` and immutable `Device` identity. Metadata supplied by a tenant or MQTT client is not proof of issuance.
6. CN may provide a stable lookup value for Mosquitto username mapping, but CN alone is never authorization. The certificate chain and policy, registered credential fingerprint/serial, device lifecycle, and current assignment must all validate.
7. Credential issuance, activation, renewal/rotation, revocation, enrollment approval/denial, and authorization-projection changes are auditable and correlated. Audit data must not contain private keys, bootstrap secrets, or unrestricted CSRs.
8. Suspension, revocation, retirement, release, and reassignment invalidate old authorization. Reassignment requires a new credential under the existing M5.1 behavior.
9. Any inability to establish trustworthy certificate identity or current authorization denies access. No self-signed, anonymous, stale-cache, or payload-identity fallback is allowed.
10. Django integration uses broker-neutral device and credential contracts. Mosquitto-specific ACL generation and reload behavior stay behind infrastructure adapters.

## Product Owner-approved provisioning baseline

- Initial target is ESP32-WROOM-32U; exact chip revision, ESP-IDF support, crypto/TLS behavior, and recovery are engineering-validation items, not confirmed capabilities.
- Provision locally over BLE using ESP-IDF Security 2 (SRP6a and AES-256-GCM). Each device has a unique PoP with at least 128 bits of entropy, provisioned by a trusted manufacturing/provisioning process through a QR label; never share PoPs between devices.
- Use an operator-mediated one-time token with a 15-minute validity, single use, and binding to device UUID plus current tenant assignment. Store only the token hash on the backend.
- The POC CA candidate is `step-ca`; compare it with HashiCorp Vault PKI. Neither is a final production CA. Proposed hierarchy is an offline Root CA and online Intermediate CA; use HSM/PKCS#11 for Intermediate signing where feasible. Encrypted software key storage is only for an isolated POC, with limitations documented.
- Target profile: CN = immutable Registry UUID; SAN URI = `urn:supa:device:{device_id}`; ECDSA P-256, EKU `clientAuth`, 90-day validity; start renewal 30 days before expiry, rotate with a new key, and retain the old valid credential until the new certificate is verified and activated.
- Maximum revocation propagation target is 60 seconds from committed Registry mutation to effective broker denial, including established MQTT sessions. It is not proven by M5.2.0; lifecycle, credential, and assignment mutations must enqueue durable transactional outbox invalidations, and adapter/reconciler behavior must fail closed.

## Existing M5.1 contract and integration implications

- Registration creates a `pending_registration` device and an active tenant assignment. Activation requires a currently valid verified credential and active assignment.
- `DeviceCredential` stores serial, SHA-256 fingerprint, issuer reference, validity, status, revocation time, and optional external reference; it has uniqueness constraints for fingerprint and issuer/serial. Private-key material is rejected by model/service validation.
- `attach_device_credential()` creates **pending, unverified metadata** and is reachable from tenant-admin API. It is not certificate issuance or activation. Trusted verification and activation are separate service boundaries; ordinary tenant API callers must not gain access to a signing/activation capability.
- `resolve_mtls_device_principal()` expects the transport to have verified the peer certificate and checks the active credential, device lifecycle, and requested active tenant assignment. The tenant argument is an untrusted selector, not a payload assertion.
- Revoking the last valid credential suspends an active device. Revoked/retired lifecycle transitions revoke pending/active credentials. Release/reassignment revokes pending/active credentials and returns a non-terminal device to `provisioning`.
- Audit persistence is append-only. A generic transactional outbox exists, but current device lifecycle/credential services do not publish authorization-projection events through it. M5.2 implementation must close that integration gap atomically; do not change M5.1 lifecycle semantics as part of this architecture-only task.
- The verifier contract currently accepts metadata rather than a defined certificate-chain evidence object. Implementation must define how the exact issued leaf certificate is safely presented, parsed, verified, and bound without persisting private-key material or trusting caller-asserted metadata.

## Trust boundaries and logical components

| Boundary | Owns | Must not own / trust |
|---|---|---|
| Device (initial target ESP32-WROOM-32U) | Unique locally generated private key in encrypted NVS; CSR and PoP | Tenant ID, lifecycle, or topic claims as authorization; do not assume secure-element backing or non-exportability |
| SUPA Device Registry (Django/PostgreSQL) | Immutable device ID, assignment history, lifecycle, credential metadata/status, audit | CA signing key or device private key |
| Enrollment authorization boundary | Device eligibility, approval, one-time enrollment transaction and replay protection | Tenant-admin assertion as sufficient signing authority |
| PKI issuer/verifier boundary | CA policy, certificate issuance and chain/profile verification, revocation publication | Registry as a place to store signing keys; broker as system of record |
| Authorization projection | Derived allow/deny state for a device and its currently assigned tenant | Independent identity source or authority over Registry state |
| MQTT broker adapter/data plane | Verify configured transport trust; enforce mapped per-device topic permissions | Unverified CN, client username, topic, payload, or stale projection as sole authority |
| Operations / approvers | Separation of duties, controlled recovery and key operations | Unreviewed direct database edits or secret material in tickets/logs |

These are logical boundaries; they do not prescribe one process, product, or deployment topology. A dedicated provisioning service is an open question, not a requirement implied by this diagram.

## Target enrollment and issuance flow

1. **Register:** an authorized tenant administrator creates the M5.1 `Device` and active `DeviceAssignment`. Registration alone never authorizes issuance.
2. **Provision PoP:** a trusted manufacturing/provisioning process creates a unique PoP (minimum 128 bits entropy) and a per-device QR label. Treat the label/PoP as a secret, control access and custody, and never reuse or cross-share it. Define recovery without weakening the device binding.
3. **Authorize enrollment:** an operator obtains a one-time token valid for 15 minutes, bound to the immutable device UUID and current tenant assignment. It is single-use/replay-resistant; backend persistence contains only the token hash. Re-check Registry lifecycle and assignment at token issue and consumption.
4. **Establish local BLE session:** use ESP-IDF Security 2 with SRP6a and AES-256-GCM. The operator-mediated workflow presents the matching PoP and enrollment token over the protected BLE provisioning exchange. Validate exact ESP-IDF/hardware interoperability before treating this as available.
5. **Generate key and CSR:** the device generates its ECDSA P-256 private key locally, stores it in encrypted NVS, and creates the CSR/proof of possession locally. The private key never leaves the device; encrypted NVS must not be represented as a dedicated secure element or guaranteed non-exportable TLS key.
6. **Authorize the request:** the enrollment boundary validates PoP, token hash/expiry/single use/device-assignment binding, device lifecycle, current active assignment, proof of possession, and replay state. Identity is derived from the Registry, not arbitrary CSR fields. Any stale assignment or unavailable authority fails closed.
7. **Persist issuance intent and issue:** before the external issuer call, persist the durable issuance intent, canonical request digest, and stable idempotency key. Call the selected isolated POC issuer with the approved target profile. `step-ca` is the primary POC candidate; HashiCorp Vault PKI is the comparison candidate; neither is the production CA decision.
8. **Verify and bind:** verify the actual certificate chain/profile/key and derive CN, SAN, issuer, serial, validity, and SHA-256 fingerprint. Bind the evidence to exactly the authorized pending `DeviceCredential`; reject duplicates/mismatches and audit. Issued-but-unbound certificates remain unauthorized.
9. **Activate and authorize transport:** activate only through the trusted verifier boundary and existing M5.1 lifecycle preconditions. A broker-neutral resolver checks the full certificate-to-credential binding, lifecycle, and current assignment. Mosquitto CN mapping is only a lookup projection, never sole authorization.
10. **Record outcome:** correlate enrollment, token consumption, issuance/reconciliation, verification, activation, and denial. Never log token values, PoP, private keys, or unnecessary CSR subject data.

## Enrollment, PoP, and device key custody

The approved initial target is ESP32-WROOM-32U. Validate exact chip revision, ESP-IDF version, Security 2 behavior, ECDSA P-256 CSR/TLS support, encrypted NVS, firmware update, and recovery. Do not infer a dedicated secure element or guaranteed non-exportable TLS key. Flash Encryption and Secure Boot are required production hardening, but their configuration and recovery remain to be validated on the exact target.

The approved bootstrap direction is the operator-mediated, device-and-assignment-bound, 15-minute single-use token plus unique PoP over local BLE Security 2—not fleet credentials, a reusable shared secret, or an assumed manufacturer attestation service. Store only the token hash backend-side. Define the trusted QR-label process, PoP rotation/replacement, lost-label recovery, operator authorization, and audit handling. Any unsupported hardware behavior must be documented and escalated for an explicit architecture decision rather than silently changing the approved model.

## PKI candidates, hierarchy, and signing-key custody

The Product Owner-approved POC comparison is:

| Candidate | POC role | Required comparison; not yet established |
|---|---|---|
| Smallstep `step-ca` | Primary isolated POC candidate | Verify target profile support, certificate issuance and renewal flows, stable request/operation lookup and idempotency behavior, revocation/CRL outputs, recovery, observability, and HSM/PKCS#11 feasibility for the Intermediate key. |
| HashiCorp Vault PKI | Comparison candidate | Evaluate the same profile, issuance/idempotency/reconciliation, revocation, recovery, operational, and key-custody requirements under the intended isolated test setup. |

Neither candidate is selected as the final production CA. Record test evidence and differences before requesting final product/operator approval. The POC must use synthetic credentials and an isolated test CA only.

The approved proposed hierarchy is an **offline Root CA** and an **online Intermediate CA**. Use HSM/PKCS#11 for the Intermediate signing key where feasible; verify exact integration and operational recovery. Encrypted software key storage may be used only in the isolated POC, with limitations documented, and does not establish production key custody. Keep signing authority separate from Django, PostgreSQL, and Mosquitto. These are logical trust boundaries and do not mandate a new microservice, container, or deployment topology.

## Approved target certificate profile and identity

The approved target profile is CN = immutable SUPA Device Registry UUID; SAN URI = `urn:supa:device:{device_id}`; ECDSA P-256; EKU `clientAuth`; 90-day validity. Start renewal 30 days before expiry and rotate with a new private key. Keep the old valid credential until the replacement certificate is verified and activated. Verify that ESP-IDF, the selected POC issuer, certificate parser, and Mosquitto interoperate with the exact CN/SAN/profile; do not treat untested support as proven.

The M5.2.0 POC demonstrates that `require_certificate true` with `use_identity_as_username true` maps CN to the MQTT username and that a client-supplied CONNECT username does not override it. It does not extract URI SAN as the broker username and does not prove Registry synchronization or authorization; see [M5.2.0 POC findings](mqtt-poc-results.md).

CN and SAN are identifiers, not authorization. Resolve the certificate to one immutable `Device.id`; derive CN/SAN, issuer, serial, validity, and SHA-256 fingerprint from the actual leaf certificate. Bind that evidence to the exact `DeviceCredential`; verify chain, EKU, key/profile, lifecycle, and current active assignment. A tenant ID, username, payload, CSR claim, or caller-supplied metadata cannot override Registry state. Use separate server/device profiles, reject unsupported algorithms and unknown critical extensions, and avoid unnecessary personal data.

## Certificate lifecycle

### Issuance intent, idempotency, and reconciliation

Issuance crosses two independent transaction domains: SUPA's PostgreSQL transaction and the external issuer's signing/recording operation. They cannot be committed atomically as one transaction. The design must assume a process crash, timeout, database outage, or lost response can occur after the issuer has signed but before Django has durably recorded the result. An error or missing response is therefore not evidence that issuance failed.

Before making an external call, commit a durable **issuance intent** in a short PostgreSQL transaction. The intent has a unique immutable `issuance_id`; binds to one eligible immutable `Device.id`, current `DeviceAssignment` identity/version, authorized enrollment, and a pre-authorized credential slot/target; records the approved issuer/profile version and canonical request digest; and carries a lifecycle state, timestamps, and later the issuer's stable operation reference. The exact persistence model (a separate issuance-intent record or equivalent) is a future implementation decision: M5.1 `DeviceCredential` requires certificate serial and fingerprint, so an incomplete certificate must not be represented as an active credential. Every repeated client request for the same authorized operation resolves to the same issuance intent, not a newly created signing operation.

Use the `issuance_id` (or a stable value derived from it) as the issuer idempotency key on every attempt. The key is bound to the canonical request digest; reusing it with a different device, CSR/public key, assignment binding, or profile is a conflict and must be rejected. The issuer's idempotency contract must guarantee either that replay returns the original result without signing a second certificate or that the original operation can be queried by the stable ID.

If an issuer has no native idempotency support, an adapter must provide a durable operation ledger and a stable issuer-side operation reference/lookup before automatic retries are allowed. The lookup must distinguish an operation still in progress or temporarily absent from a terminal, authoritative `not issued` result; a transient `not found` response is not sufficient because the original signing request may still complete later. Retry requires issuer-side idempotency, or a definitive terminal result/fencing mechanism that prevents the original operation from signing after retry. A local ledger alone cannot prove whether an external signer completed after a lost response. If the issuer cannot provide these guarantees, an `outcome_unknown` intent must not be blindly resubmitted: quarantine it for operator reconciliation, locate/revoke any possible issued certificate, and only then authorize a new intent. Do not claim at-most-once issuance from a Django database constraint alone.

#### Proposed intent state progression

These are conceptual persisted states for review, not an approved schema or change to M5.1 lifecycle:

| Intent state | Meaning and next action |
|---|---|
| `authorized` | Eligibility and approval committed; intent and idempotency key are durable; external call has not been confirmed |
| `submitting` | Issuer call is in progress; duplicate workers must use the same key and request digest |
| `outcome_unknown` | Timeout, lost connection, or process failure leaves issuer outcome uncertain; query by issuance ID/key, never assume failure |
| `issued_unbound` | Issuer confirms success, but the leaf certificate is not yet verified and bound to the target `DeviceCredential`; no broker access |
| `bound_pending_activation` | Verified serial/fingerprint/identity are durably bound to the correct pending credential; normal trusted M5.1 activation preconditions still apply |
| `completed` | Issuance intent is reconciled and bound; credential activation remains a separate Registry lifecycle state |
| `failed_definitive` | Issuer confirms no certificate was issued; retry only according to the same intent/key contract or close it and explicitly authorize a replacement |
| `quarantined` | A certificate may exist but cannot be safely bound (assignment changed, identity mismatch, ambiguous response, or repeated reconciliation failure); deny access and resolve by binding only after policy checks or revocation |
| `revocation_pending` / `revoked` | Orphan/invalid issued certificate is being revoked / revocation is confirmed; keep deny projection and audit throughout |

The implementation may refine the state names, but must preserve the distinctions between definite failure, uncertain outcome, issued-but-unbound, verified binding, activation, and revocation. Credential status (`pending`, `active`, `revoked`) remains governed by the existing M5.1 `DeviceCredential`; an issuance-intent status must not make a credential active by itself.

#### External call and lost-response recovery

1. In a short database transaction, validate current device lifecycle and active assignment; persist the authorized intent, request digest/idempotency key, and audit record. Commit before contacting the issuer. Do not hold a database transaction or row lock open over a network call.
2. Call the issuer with the same stable issuance ID/idempotency key and canonical request on every retry. If the result is a definite rejection-before-signing, record `failed_definitive` and its safe reason. If the connection times out or the response is ambiguous, record `outcome_unknown` if PostgreSQL is available; if it is not, leave the committed intent in its prior in-flight state for reconciliation.
3. A reconciler queries the issuer by the stable issuance ID/key. Retry is permitted only when the issuer confirms a terminal no-issuance outcome (or an equivalent fence makes the original request unable to complete), and only with the same idempotency key and request digest. A transient not-found or in-progress status remains `outcome_unknown`. If the issuer confirms issuance, retrieve the original certificate/result and continue verification; never submit a new intent just because Django did not receive the first response. If the issuer cannot resolve the result, quarantine and escalate; do not guess.
4. Verify the actual certificate chain/profile, proof-of-possession binding, identity, serial, issuer and fingerprint. Re-read the Registry and confirm the original device and authorized assignment/lifecycle are still eligible. A stale intent after release/reassignment/suspension cannot bind or grant access.
5. In a separate short PostgreSQL transaction, atomically bind the verified certificate-derived serial and SHA-256 fingerprint to the exact authorized pending `DeviceCredential`/credential slot, advance the intent state, and append audit records. Unique constraints and intent ownership prevent duplicate binding. Activation remains a separate trusted M5.1 operation.
6. Broker authorization resolves the full verified certificate to the active Registry credential and current device/assignment. Until the binding transaction commits and all M5.1 authorization conditions pass, the certificate has no authorization projection; CN alone never grants access.

#### Database failure and orphan certificates

If signing succeeds but PostgreSQL is unavailable, the issuer record is the evidence to reconcile later; no database record or local memory is treated as proof of a failed issue. The broker must deny the certificate because no matching active fingerprint-bound Registry credential exists. On recovery, reconciliation either verifies and binds the exact issued certificate if the original intent, device, assignment and lifecycle remain eligible, or quarantines and requests issuer revocation. If the issuer cannot revoke immediately, the orphan remains denied locally, is tracked as `revocation_pending`, raises an operational alert, and is retried/reconciled until revocation is confirmed. Never repurpose an orphan certificate for another device or tenant.

A binding/database failure after certificate verification does not roll back the already-completed external signature. Retry the **local binding** idempotently against the same intent and certificate; do not issue again. If identity, request digest, assignment, profile, serial, or fingerprint does not match, quarantine and revoke rather than attaching caller-supplied metadata. If recording the quarantine also fails, the issuer-side lookup/revocation process must still make the operation discoverable and alert operators; access remains fail-closed because no Registry binding exists.

The intent, local DeviceCredential binding, audit entry, and any Registry invalidation/outbox intent that is required by approved integration may be committed atomically within PostgreSQL. The remote issuer call, CA signing, CRL publication, and broker projection/reload are external operations and cannot be included in that PostgreSQL atomic commit. Use idempotent calls, durable intent, reconciliation, audit, and deny-by-default authorization to manage the gap; do not claim a distributed atomic transaction.


### Initial enrollment and issuance

Issuance is contingent on an eligible Registry identity and trusted bootstrap proof. The target flow above uses the durable issuance-intent protocol. A definite issuer or Registry rejection creates no usable credential; an uncertain result is reconciled, never treated as a definite failure. No certificate receives broker authorization before certificate-derived serial and fingerprint are verified and bound to its exact `DeviceCredential`.

### Renewal and rotation

1. Start renewal 30 days before the 90-day certificate expires, subject to verified clock and issuer behavior.
2. Recheck current Registry lifecycle and assignment at request, issuance, binding, and activation to close reassignment races. A tenant change does not carry old authorization forward.
3. Generate a new ECDSA P-256 private key locally and prove possession of it; never copy an old key/certificate to replacement hardware or export the private key for recovery.
4. Verify the new certificate and bind it to a separate exact `DeviceCredential`. Keep the old still-valid credential until the new certificate is verified and activated; only then retire/revoke the old credential according to the approved transition policy.
5. Preserve credential and audit history. A failed renewal never extends an expired credential or silently restores a revoked one. Test duplicate/concurrent renewals, partial failure, loss of connectivity, rollback, and lost-key/device recovery.

### Revocation and authorization propagation

Registry lifecycle/assignment/credential state is authoritative. Revocation requires both PKI revocation publication and authorization projection invalidation:

1. In the same Registry transaction, change credential/device/assignment state using existing M5.1 semantics, append the audit record, and enqueue a versioned authorization-change event through the existing transactional outbox. Current M5.1 device services write audit records but do not yet enqueue these projection events; this is implementation work, not a claim that propagation exists today.
2. A broker-neutral projector consumes events idempotently and recomputes from current Registry state; event payloads are invalidation hints, not trusted authorization facts. Use a monotonic revision/version or equivalent ordering so delayed events cannot reinstate stale permissions.
3. Publish updated revocation material and least-privilege device ACL projection through the selected infrastructure adapter. For Mosquitto, the M5.2.0 POC documented ACL-file reload via SIGHUP; CRL rejection was demonstrated only on a new TLS handshake after broker restart. Hot CRL reload is unproven; see [M5.2.0 POC findings](mqtt-poc-results.md).
4. The approved target is effective denial within 60 seconds of the committed Registry mutation, including termination of already-established MQTT sessions. Remove permissions and actively terminate affected sessions by the deadline. ACL reload alone is insufficient evidence of session termination: the POC showed delivery stopped on an existing subscription, but did not establish TCP disconnect or production Registry-to-broker propagation.
5. Reject authorization when the projector is stale beyond its approved bound or cannot prove current status. Registry, PKI, or projection outage must not extend access by refreshing an allow cache. An already established connection must not retain indefinite stale permissions.
6. Reconciliation compares the derived broker projection with current Registry state after restart, missed events, and operator recovery. Failure/partial publication stays deny-by-default; never publish a partially generated permissive ACL.

The 60-second maximum including existing sessions is a Product Owner-approved target, not a demonstrated guarantee. Define and record the test topology, load, timing boundaries, and failure/recovery conditions; measure from committed lifecycle/credential/assignment mutation to effective broker denial. Fail closed immediately on stale/unavailable state. Do not claim the target is satisfied until measured and verified; report any gap for an explicit architecture decision. Production authorization still requires separate approval.

## Audit and event requirements

Audit at minimum: enrollment requested/approved/denied; issuer request/result; verification result; credential attached/activated/rotated/revoked/expired; device suspension/revocation/retirement; assignment release/reassignment; projection publication/reconciliation; and relevant operator recovery actions. Include device/credential IDs, tenant resolved by Registry, actor/system principal, correlation ID, outcome/reason code, issuer/profile reference, and timestamps. Do not log private keys, one-time tokens, raw secret-bearing CSR data, or full certificate/key bundles.

Use the existing append-only audit service for security audit facts and the existing M2 transactional outbox for post-commit integration work. Do not use outbox delivery as the sole audit record. Broker-neutral events should express domain facts/invalidations; Mosquitto file shape, SIGHUP, CRL paths, plugin behavior, and username mapping belong in the Mosquitto adapter.

## Threat model and mitigations

| Threat / trust failure | Required mitigation and verification |
|---|---|
| Tenant administrator registers a device and attempts to mint/self-approve a certificate | Separate registration from platform-controlled enrollment approval and signing; deny tenant access to issuer/activation capability; audit denied attempts |
| Unregistered, released, suspended, reassigned, or terminal device presents a CSR/certificate | Check current Registry device, lifecycle and assignment both at enrollment/issuance and authorization; bind to immutable device ID; deny old credential after reassignment |
| Attacker steals/replays enrollment authorization or CSR | 15-minute device/assignment-bound, single-use token with hash-only backend storage; unique PoP, proof of possession, nonce/replay controls, rate limits and audit; validate BLE/QR recovery without weakening binding |
| CA signing key or issuer service is compromised | Separate signing boundary, least privilege, protected key custody, rotation/recovery and incident procedures; revoke affected issuer chain and fail closed |
| Device private key is extracted or cloned | Unique locally generated key per device, encrypted NVS, 90-day target validity, rotation/revocation and replacement workflow; do not claim secure-element backing or non-exportability; validate Flash Encryption/Secure Boot and exact-hardware physical-extraction limits |
| CSR/CN/SAN/tenant identity spoofing or serial/fingerprint substitution | Issuer derives identity from approved Registry transaction; verifier parses actual cert and compares chain, fingerprint, serial, issuer and device; never trust client username/topic/payload |
| Stale ACL/CRL, missed outbox event, broker restart, or existing MQTT session after revocation | Versioned projection, bounded freshness, deny-on-staleness, reconciliation, active session termination within the approved 60-second target, and operational alerting; POC shows limits, not production guarantees |
| Registry, PKI, database or projector unavailable | Fail closed for new enrollment, issuance and authorization; no anonymous/self-signed fallback; define effects on existing sessions and safe recovery |
| Secret/CSR/certificate material leaks through logs, APIs, backups or repository | Redaction and schema allowlists, no private keys in application data, limited CSR/certificate handling, synthetic tests, repository/secret scanning and access controls |
| Compromised broker or overprivileged backend publisher crosses tenants | Broker has no identity authority; minimize separate service principals and topic ACLs; derive tenant from Registry, test cross-tenant isolation and service identity scope |
| Clock skew causes premature/late acceptance or renewal | UTC validity checks, bounded and approved clock skew, synchronized infrastructure, test not-before/expiry boundaries and alert on clock health |

## Engineering validation and production decisions still open

The Product Owner-approved policy direction is recorded above; these items need evidence, Lead Architect review, or separate production authorization:

1. Compare `step-ca` (primary isolated POC candidate) with HashiCorp Vault PKI; choose no final CA until evidence and the accountable production operator are reviewed.
2. Validate exact ESP32-WROOM-32U chip revision, ESP-IDF Security 2 SRP6a/AES-256-GCM, ECDSA P-256 CSR/TLS support, encrypted NVS, firmware update, Flash Encryption, Secure Boot, and recovery. Do not claim secure-element backing or guaranteed non-exportability.
3. Validate trusted per-device PoP QR creation/replacement and BLE recovery without PoP reuse; preserve the approved 128-bit minimum entropy and token constraints.
4. Evaluate offline Root/online Intermediate operations, HSM/PKCS#11 feasibility, software-key POC limitations, backup, compromise response, and recovery.
5. Verify the approved certificate profile (CN UUID, SAN URI, P-256, `clientAuth`, 90 days/30-day renewal) across hardware, issuer, parser, and broker.
6. Implement and measure transactional outbox/projection/reconciliation and the 60-second denial target, including established sessions, outages, restarts, and fail-closed behavior.
7. Complete runbooks, monitoring, security review, and explicit approval for production CA, secrets, enrollment endpoints, tenant devices, and rollout.

The final CA product and production deployment are not approved by this proposal.

## Related documents

- [M5.1 Device Registry](device-registry.md)
- [MQTT Broker Architecture](mqtt-broker.md)
- [M5.2.0 Mosquitto POC findings](mqtt-poc-results.md)
- [ADR-018: Self-hosted Mosquitto](adr-018-self-hosted-mosquitto.md)
- [M5.2.1 implementation and security verification plan](../milestones/m5-2-1-pki-provisioning.md)
- [M5.2 Device Connectivity milestone](../milestones/m5-2-device-connectivity.md)
- [Integration and device contracts](integration-contracts.md)
