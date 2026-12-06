# PKI and Device Provisioning Architecture

**Status:** Architecture proposal for M5.2.1; implementation decisions remain open pending Lead Architect and Product Owner review. This document does not select a CA product, trust hierarchy, bootstrap method, or production policy.
**Owner:** Platform Core / Device Registry.

## Purpose and scope

Define the security boundaries and target flows for enrolling a registered device, issuing and binding a certificate, renewing or rotating credentials, and propagating revocation to MQTT authorization. This is preparation for implementation, not a production PKI design or deployment.

M5.1 provides the platform-owned `Device` identity, `DeviceAssignment` history, `DeviceCredential` metadata, lifecycle and authorization services, audit persistence, and the `DeviceCertificateVerifier` boundary. The Registry remains the authority for device identity, credential state, lifecycle, and the current tenant assignment. A device identity is not a certificate: a device can have a history of credentials, and a certificate is usable only while its credential and current Registry authorization are valid.

M5.2.0 evidence is available on open, unmerged [PR #11](https://github.com/onegri-wakwaw/supa/pull/11), head `9b53353c19f8f462d2554acfc7746ab9a3aacad2`. The POC validates Mosquitto mTLS, CN-to-username mapping, ACL isolation/reload, and CRL rejection for new connections after broker restart. It is reference evidence only, is not in `main`, and does not implement production PKI, enrollment, Registry synchronization, or live CRL reload. See the PR branch's `docs/architecture/mqtt-poc-results.md` for the test claims and limits.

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

The M5.2.0 Mosquitto POC demonstrates that `require_certificate true` with `use_identity_as_username true` maps the certificate CN to the MQTT username and that a client-supplied CONNECT username does not override that value. The candidate CN is the immutable SUPA device UUID. This is POC evidence from PR #11, not proof of Registry synchronization or authorization.

Regardless of chosen profile:
- certificate identity must resolve unambiguously to one immutable `Device.id`; tenant ID must not be the long-lived device identity;
- CN is a lookup hint only. Exact issuer chain, certificate fingerprint and serial binding, validity, key usage/extended key usage, device lifecycle and active assignment still determine authorization;
- the verifier must derive serial and SHA-256 fingerprint from the actual leaf certificate and bind both to the correct `DeviceCredential` and device; supplied metadata alone is insufficient;
- restrict the certificate to the approved device-client purpose, avoid unnecessary personal data, reject unknown critical extensions and unsupported algorithms, and use separate server/device profiles;
- exact SAN/CN representation, algorithms/strength, extensions, serial format, lifetime and profile version require approval before code or production issuance.

## Certificate lifecycle

### Initial enrollment and issuance

Use the target flow above. Issuance is contingent on an eligible Registry identity and trusted bootstrap proof. A failed signer or Registry lookup returns a denial/unavailable result and creates no usable credential. Duplicate requests must be idempotent without reissuing a second credential or exposing an existing secret.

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
3. Publish updated revocation material and least-privilege device ACL projection through the selected infrastructure adapter. For Mosquitto, ACL-file reload via SIGHUP was demonstrated in PR #11; CRL rejection was demonstrated only on a new TLS handshake after broker restart. Hot CRL reload is unproven.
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
- [ADR-018: Self-hosted Mosquitto](adr-018-self-hosted-mosquitto.md)
- [M5.2.1 implementation and security verification plan](../milestones/m5-2-1-pki-provisioning.md)
- [M5.2 Device Connectivity milestone](../milestones/m5-2-device-connectivity.md)
- [Integration and device contracts](integration-contracts.md)
