# PKI and Device Provisioning Architecture

**Status:** M5.2.1 architecture proposal; implementation decisions remain open pending Lead Architect and Product Owner review. M5.2.0 is complete and its POC evidence is included in `main`. This document does not select a CA product, trust hierarchy, bootstrap method, or production policy.
**Owner:** Platform Core / Device Registry.

## Purpose and scope

Define the security boundaries and target flows for enrolling a registered device, issuing and binding a certificate, renewing or rotating credentials, and propagating revocation to MQTT authorization. This is preparation for implementation, not a production PKI design or deployment.

M5.1 provides the platform-owned `Device` identity, `DeviceAssignment` history, `DeviceCredential` metadata, lifecycle and authorization services, audit persistence, and the `DeviceCertificateVerifier` boundary. The Registry remains the authority for device identity, credential state, lifecycle, and the current tenant assignment. A device identity is not a certificate: a device can have a history of credentials, and a certificate is usable only while its credential and current Registry authorization are valid.

The M5.2.0 POC harness and findings are now included in `main` following PR #11's squash merge. The pinned Mosquitto POC passed 12 security assertions and validated mTLS, CN-to-username mapping, per-device/cross-tenant ACL behavior, ACL reload removing permissions from an existing subscription, and CRL rejection for new connections after broker restart. It remains reference evidence only: it does not implement production PKI, enrollment, Registry synchronization, or live CRL reload. See [M5.2.0 POC findings](mqtt-poc-results.md) for scope, CI evidence, and limitations.

## Non-negotiable security invariants

1. Each physical device has a distinct cryptographic identity and unique key pair. Never use shared fleet credentials.
2. Private keys are generated and retained on the device or approved secure hardware. They must never enter PostgreSQL, ordinary APIs, application/broker logs, repository files, backups of application data, or support bundles.
3. Tenant device registration does not authorize certificate issuance. A tenant administrator cannot mint, sign, or self-approve a trusted credential.
4. Issuance requires a trusted enrollment authorization tied to an existing, eligible `Device` and its current active `DeviceAssignment`; device-supplied tenant claims are not authority.
5. The trusted verifier derives serial number, issuer identity/reference, validity, and SHA-256 certificate fingerprint from the certificate it verifies. It binds that evidence to exactly one `DeviceCredential` and immutable `Device` identity. Metadata supplied by a tenant or MQTT client is not proof of issuance.
6. CN may provide a stable lookup value for Mosquitto username mapping, but CN alone is never authorization. The certificate chain and policy, registered credential fingerprint/serial, device lifecycle, and current assignment must all validate.
7. Credential issuance, activation, renewal/rotation, revocation, enrollment approval/denial, and authorization-projection changes are auditable and correlated. Audit data must not contain private keys, bootstrap secrets, or unrestricted CSRs.
8. Suspension, revocation, retirement, release, and reassignment invalidate old authorization. Reassignment requires a new credential under the existing M5.1 behavior.
9. Any inability to establish trustworthy certificate identity or current authorization denies access. No self-signed, anonymous, stale-cache, or payload-identity fallback is allowed.
10. Django integration uses broker-neutral device and credential contracts. Mosquitto-specific ACL generation and reload behavior stay behind infrastructure adapters.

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
| Device / secure hardware | Unique private key; CSR and proof of possession | Tenant ID, lifecycle, or topic claims as authorization |
| SUPA Device Registry (Django/PostgreSQL) | Immutable device ID, assignment history, lifecycle, credential metadata/status, audit | CA signing key or device private key |
| Enrollment authorization boundary | Device eligibility, approval, one-time enrollment transaction and replay protection | Tenant-admin assertion as sufficient signing authority |
| PKI issuer/verifier boundary | CA policy, certificate issuance and chain/profile verification, revocation publication | Registry as a place to store signing keys; broker as system of record |
| Authorization projection | Derived allow/deny state for a device and its currently assigned tenant | Independent identity source or authority over Registry state |
| MQTT broker adapter/data plane | Verify configured transport trust; enforce mapped per-device topic permissions | Unverified CN, client username, topic, payload, or stale projection as sole authority |
| Operations / approvers | Separation of duties, controlled recovery and key operations | Unreviewed direct database edits or secret material in tickets/logs |

These are logical boundaries; they do not prescribe one process, product, or deployment topology. A dedicated provisioning service is an open question, not a requirement implied by this diagram.

## Target enrollment and issuance flow (proposal)

1. **Register:** an authorized tenant administrator registers a device using M5.1. The resulting device and active assignment are the only starting record; registration does not issue a credential.
2. **Approve enrollment:** an independently authorized platform workflow creates or approves an enrollment transaction scoped to the device ID and current assignment identity/version. The authorization should be short-lived, single-use, replay-resistant, and not sufficient to enroll another device. Its delivery and bootstrap trust mechanism are open decisions.
3. **Generate key:** the device creates its own key pair locally and protects the private key in a hardware-backed store where the selected device supports it. It never uploads the key. The device creates a CSR and proves possession during the authenticated enrollment exchange.
4. **Authorize CSR:** the enrollment boundary validates approval, token/attestation, proof of possession, replay/expiry, device lifecycle, active assignment and tenant status. It rejects unknown, released, suspended, terminal, ambiguous, or reassigned devices. Identity fields are assigned from trusted Registry state, not copied from arbitrary CSR subject fields.
5. **Issue:** a separately controlled signer applies an approved certificate profile and signs only the authorized request. Django and the broker never receive CA signing keys. Issuance is denied if the Registry or policy service cannot be consulted successfully.
6. **Verify and bind:** the trusted verifier validates the exact issued certificate and chain, profile, device identity, proof-of-possession relationship, serial, issuer, validity, and fingerprint. It derives certificate metadata itself and creates/updates one pending `DeviceCredential` for the bound device. Duplicate or mismatched serial/fingerprint/device bindings are rejected and audited.
7. **Activate:** the credential is activated only through the trusted verifier boundary and existing M5.1 lifecycle preconditions: current assignment, eligible lifecycle, and currently valid credential. Tenant registration or a tenant-admin API request cannot activate it by assertion.
8. **Authorize transport:** a broker-neutral resolver checks exact credential identity plus current Registry lifecycle and assignment. For Mosquitto, the POC's UUID-formatted CN may be used as a lookup/username projection only after the Registry binding is confirmed. A CN collision, unknown identity, fingerprint/serial mismatch, or ambiguous result is denied.
9. **Record outcome:** persist correlated audit outcomes for approval, issuance, verification, activation, and denial. Never include token values, private keys, or unnecessary CSR subject data in audit metadata.

## Bootstrap and key custody options (open)

Bootstrap trust is a product/security decision. Candidate approaches include:

| Approach | Operational complexity | Security boundary / risks | Self-hosted fit and maintainability |
|---|---|---|---|
| Per-device manufacturing credential or hardware attestation | High coordination with manufacturing, inventory, replacement, and secure factory processes | Strong device binding when the attestation chain and factory custody are trustworthy; factory compromise can affect a batch | Good fit for controlled production volumes/hardware; requires a supported device root of trust and supply-chain controls |
| Operator-mediated, one-time enrollment secret or physical commissioning | Moderate human workflow and secure delivery/recovery operations | Can be safe if unique, narrowly scoped, short-lived, single-use, bound to device/assignment and rate-limited; interception or operator misuse remains a risk | Practical for early deployments and self-hosting; less scalable and requires auditable operator controls |
| Pre-shared bootstrap credential per device | Moderate inventory/rotation work | Acceptable only if unique, protected and limited to enrollment; a shared fleet secret is prohibited; extraction can enable impersonation until revoked | Often practical for constrained hardware; ongoing secret inventory and reset procedures are material costs |
| Public-key ecosystem / hardware-backed attestation with remote enrollment | Higher initial integration and device-compatibility burden | Strong proof of possession and potentially non-exportable keys, subject to root-of-trust and vendor trust assumptions | Durable for supported device families; suitability depends on actual ESP32 variant, hardware and manufacturing capabilities |

Private-key custody candidates are likewise open: non-exportable secure element/TEE where hardware support is proven; device-local protected key storage with an explicitly reviewed physical-extraction threat; or a manufacturing-installed unique bootstrap key as a temporary trust anchor. Server-side key generation or recovery/export of device private keys is not the proposed default. No single choice is approved by this document.

## PKI / CA approach comparison (no product selected)

| Approach | Operational complexity | Security boundary | Maintainability | Self-hosted suitability |
|---|---|---|---|---|
| Independently operated PKI/CA service with a narrow issuer API | Moderate: upgrades, backup/recovery, HA, policies, and integration remain SUPA operations | Clear signer boundary separate from Django, database, and broker; signing key can be further isolated | Good if the API and certificate profiles remain stable and the service has active maintenance | Strong; best fit for the proposal if operators can own lifecycle and key custody |
| PKI capability inside an already-operated secrets-management platform | Low-to-moderate incremental work if that platform already exists; otherwise introduces another critical service | Centralizes secrets and signing controls but increases impact of secrets-platform compromise and operational coupling | Good when platform is already governed and maintained; poor if introduced only for this milestone | Strong if already operated self-hosted; adoption is not justified solely by this task |
| Dedicated hardware security appliance / offline-root plus online intermediate | High procurement, ceremony, recovery, staffing and integration burden | Strongest separation for CA key material when correctly operated; availability/recovery become explicit concerns | High specialist dependency; robust for mature scale, potentially excessive early on | Possible but requires capital, staff and a complete key ceremony/recovery plan |
| External managed CA service | Lower infrastructure operation; provider integration and contractual controls remain | Moves signing/key custody to a provider; availability, tenancy, audit and exportability need review | Potentially low maintenance, but creates provider and API dependency | Does not meet a strict self-hosted boundary; consider only if the Product Owner changes that constraint |
| Custom CA/signing implementation inside the Django application | Superficially low initial deployment work; high long-term security and maintenance burden | Conflates product authorization, application runtime and CA signing authority; application compromise risks issuance | Poor: SUPA would own cryptographic policy, key custody, revocation, auditing and upgrades | Technically self-hostable but not recommended; reject unless a separately reviewed exceptional rationale exists |

### Recommendation — requires Lead Architect and Product Owner approval

Prefer a **narrow, independently operated PKI issuer/verifier boundary**, using an established and maintained PKI capability appropriate to self-hosted operations; keep Registry authorization and tenant assignment in Django; keep CA signing material outside Django, PostgreSQL, and Mosquitto; keep broker-specific authorization behind an adapter. Start as a separate trust boundary, not automatically as a new microservice: whether it is a dedicated service, an existing controlled platform capability, or a combination remains open. Do not choose a CA product, root/intermediate topology, or bootstrap mechanism until the Product Owner approves the trade-off and operational owner.

## Certificate identity and profile (open policy, required constraints)

The M5.2.0 Mosquitto POC demonstrates that `require_certificate true` with `use_identity_as_username true` maps the certificate CN to the MQTT username and that a client-supplied CONNECT username does not override that value. The candidate CN is the immutable SUPA device UUID. This is broker-behavior evidence documented in [M5.2.0 POC findings](mqtt-poc-results.md), not proof of Registry synchronization or authorization. A URI SAN is not used as the broker username in this mapping path.

Regardless of chosen profile:
- certificate identity must resolve unambiguously to one immutable `Device.id`; tenant ID must not be the long-lived device identity;
- CN is a lookup hint only. Exact issuer chain, certificate fingerprint and serial binding, validity, key usage/extended key usage, device lifecycle and active assignment still determine authorization;
- the verifier must derive serial and SHA-256 fingerprint from the actual leaf certificate and bind both to the correct `DeviceCredential` and device; supplied metadata alone is insufficient;
- restrict the certificate to the approved device-client purpose, avoid unnecessary personal data, reject unknown critical extensions and unsupported algorithms, and use separate server/device profiles;
- exact SAN/CN representation, algorithms/strength, extensions, serial format, lifetime and profile version require approval before code or production issuance.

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

1. An authenticated existing credential or approved recovery path requests renewal for the same registered device and proves possession of the new key. A tenant change does not carry forward old authorization.
2. The enrollment boundary rechecks current lifecycle and assignment at request and issuance time to close reassignment races.
3. A new unique key pair is preferred; CSR proof of possession and certificate policy are verified. Copying an old key/certificate to replacement hardware is not recovery.
4. The new certificate is verified and attached as a separate credential record. Keep the old credential usable only for an explicitly approved, bounded overlap; overlap duration and the switch/rollback policy are unresolved.
5. Verify the new credential end-to-end before authorizing it. Then revoke the old credential, publish the new authorization projection, and retain old credential/audit history. A failed renewal never extends an expired credential or silently restores revoked credentials.
6. Test duplicate renewal requests, concurrent rotation, partial failure, loss of device connectivity, and rollback. Recovery after lost key/factory reset needs a separately approved bootstrap process.

### Revocation and authorization propagation

Registry lifecycle/assignment/credential state is authoritative. Revocation requires both PKI revocation publication and authorization projection invalidation:

1. In the same Registry transaction, change credential/device/assignment state using existing M5.1 semantics, append the audit record, and enqueue a versioned authorization-change event through the existing transactional outbox. Current M5.1 device services write audit records but do not yet enqueue these projection events; this is implementation work, not a claim that propagation exists today.
2. A broker-neutral projector consumes events idempotently and recomputes from current Registry state; event payloads are invalidation hints, not trusted authorization facts. Use a monotonic revision/version or equivalent ordering so delayed events cannot reinstate stale permissions.
3. Publish updated revocation material and least-privilege device ACL projection through the selected infrastructure adapter. For Mosquitto, the M5.2.0 POC documented ACL-file reload via SIGHUP; CRL rejection was demonstrated only on a new TLS handshake after broker restart. Hot CRL reload is unproven; see [M5.2.0 POC findings](mqtt-poc-results.md).
4. Remove permissions from existing subscriptions and invalidate active sessions according to an owner-approved bound. POC evidence says ACL reload stopped delivery to an existing subscription; it does not establish TCP disconnect or production Registry-to-broker propagation.
5. Reject authorization when the projector is stale beyond its approved bound or cannot prove current status. Registry, PKI, or projection outage must not extend access by refreshing an allow cache. An already established connection must not retain indefinite stale permissions.
6. Reconciliation compares the derived broker projection with current Registry state after restart, missed events, and operator recovery. Failure/partial publication stays deny-by-default; never publish a partially generated permissive ACL.

The Product Owner must approve the revocation mechanism, maximum end-to-end propagation latency, existing-session behavior, offline policy, and recovery objective before production authorization is implemented.

## Audit and event requirements

Audit at minimum: enrollment requested/approved/denied; issuer request/result; verification result; credential attached/activated/rotated/revoked/expired; device suspension/revocation/retirement; assignment release/reassignment; projection publication/reconciliation; and relevant operator recovery actions. Include device/credential IDs, tenant resolved by Registry, actor/system principal, correlation ID, outcome/reason code, issuer/profile reference, and timestamps. Do not log private keys, one-time tokens, raw secret-bearing CSR data, or full certificate/key bundles.

Use the existing append-only audit service for security audit facts and the existing M2 transactional outbox for post-commit integration work. Do not use outbox delivery as the sole audit record. Broker-neutral events should express domain facts/invalidations; Mosquitto file shape, SIGHUP, CRL paths, plugin behavior, and username mapping belong in the Mosquitto adapter.

## Threat model and mitigations

| Threat / trust failure | Required mitigation and verification |
|---|---|
| Tenant administrator registers a device and attempts to mint/self-approve a certificate | Separate registration from platform-controlled enrollment approval and signing; deny tenant access to issuer/activation capability; audit denied attempts |
| Unregistered, released, suspended, reassigned, or terminal device presents a CSR/certificate | Check current Registry device, lifecycle and assignment both at enrollment/issuance and authorization; bind to immutable device ID; deny old credential after reassignment |
| Attacker steals/replays enrollment authorization or CSR | Unique device scope, short expiry, one-time atomic consumption, nonce/request idempotency, proof of possession, rate limits and audit; exact bootstrap mechanism is open |
| CA signing key or issuer service is compromised | Separate signing boundary, least privilege, protected key custody, rotation/recovery and incident procedures; revoke affected issuer chain and fail closed |
| Device private key is extracted or cloned | Unique key per device, hardware-backed non-exportability where supported, bounded certificate lifetime, revocation and replacement workflow; physical threat depends on selected hardware |
| CSR/CN/SAN/tenant identity spoofing or serial/fingerprint substitution | Issuer derives identity from approved Registry transaction; verifier parses actual cert and compares chain, fingerprint, serial, issuer and device; never trust client username/topic/payload |
| Stale ACL/CRL, missed outbox event, broker restart, or existing MQTT session after revocation | Versioned projection, bounded freshness, deny-on-staleness, reconciliation, tested reload/session invalidation and operational alerting; POC shows limits, not production guarantees |
| Registry, PKI, database or projector unavailable | Fail closed for new enrollment, issuance and authorization; no anonymous/self-signed fallback; define effects on existing sessions and safe recovery |
| Secret/CSR/certificate material leaks through logs, APIs, backups or repository | Redaction and schema allowlists, no private keys in application data, limited CSR/certificate handling, synthetic tests, repository/secret scanning and access controls |
| Compromised broker or overprivileged backend publisher crosses tenants | Broker has no identity authority; minimize separate service principals and topic ACLs; derive tenant from Registry, test cross-tenant isolation and service identity scope |
| Clock skew causes premature/late acceptance or renewal | UTC validity checks, bounded and approved clock skew, synchronized infrastructure, test not-before/expiry boundaries and alert on clock health |

## Open decisions — Product Owner / Lead Architect approval required

1. PKI/CA implementation or product and operational owner.
2. Root CA and intermediate hierarchy, online/offline roles, signing-key custody, backup, recovery and ceremony.
3. Device bootstrap trust and enrollment authentication/delivery model.
4. Per-device key generation, supported hardware-backed custody, manufacturing and lost-device strategy.
5. Certificate profile, identity mapping (including whether the POC CN UUID candidate is adopted), algorithms, extensions and lifetime.
6. Renewal lead time, rotation overlap, old-credential retirement and rollback policy.
7. Revocation mechanism, propagation guarantee, hot-reload/session invalidation behavior, offline policy and reconciliation SLO.
8. Whether enrollment/PKI operations require a dedicated service/process or can be hosted as an independently protected capability.
9. Enrollment approver roles, separation of duties, recovery authorization and audit retention.
10. Production availability, backup/restore, incident response and CA outage objectives.

Until these are approved, no production CA, production certificate issuance, enrollment endpoint, or infrastructure deployment is authorized by this proposal.

## Related documents

- [M5.1 Device Registry](device-registry.md)
- [MQTT Broker Architecture](mqtt-broker.md)
- [M5.2.0 Mosquitto POC findings](mqtt-poc-results.md)
- [ADR-018: Self-hosted Mosquitto](adr-018-self-hosted-mosquitto.md)
- [M5.2.1 implementation and security verification plan](../milestones/m5-2-1-pki-provisioning.md)
- [M5.2 Device Connectivity milestone](../milestones/m5-2-device-connectivity.md)
- [Integration and device contracts](integration-contracts.md)
