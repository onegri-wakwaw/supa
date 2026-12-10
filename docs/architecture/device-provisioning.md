# Device Certificate Provisioning Architecture

**Status:** Provisioning design baseline with a CA-neutral M5.2.1-A2 software slice; M5.2.0 validated CN-to-username mapping. PKI product, production issuer/operator, and enrollment trust anchor remain open. [ADR-019](adr/0019-device-pki-trust-boundary.md) remains Proposed.
**Owner:** Platform Core / Device Registry.

## Purpose

Define how a physical device obtains, proves, renews, rotates, and revokes its cryptographic identity before it is allowed to connect to SUPA over MQTT.

**Profile distinction:** this document describes the target production-security trust model, not the isolated `lab-safe` test transport. The production-security POC uses ESP-IDF Unified Provisioning over BLE with Security 2 and a unique per-device PoP/SRP password. The separate Lab-safe POC uses USB-UART with CRC32-framed, hex-encoded Wi-Fi credentials; CRC32 is not authentication or encryption, so that flow is restricted to isolated labs and disposable credentials. Lab-safe is not device enrollment or production provisioning. Neither profile has received physical acceptance or production approval; see the [Phase A consistency audit](../milestones/m5-2-1-lab-safe-consistency-audit.md).

M5.1 provides the platform device identity, tenant assignment history, credential metadata, lifecycle, and the trusted `DeviceCertificateVerifier` integration boundary. It does not issue certificates or operate a CA.

## Security invariants

1. Every device has a distinct key pair and certificate. Fleet-wide shared private keys are prohibited.
2. The private key is generated and retained on the device or suitable secure hardware. It is never uploaded to Django, stored in PostgreSQL, written to logs, or committed to source control.
3. A tenant administrator may register a device but cannot mint or self-approve a trusted certificate.
4. A certificate is not sufficient for access unless its credential record, device lifecycle, and current assignment are valid.
5. A certificate identity resolves to one immutable SUPA `device_id`; tenant ownership is resolved from the current active `DeviceAssignment`.
6. Enrollment, issuance, verification, renewal, rotation, revocation, and activation are auditable.
7. Any failure to establish trust or current authorization fails closed.

## Actors and responsibilities

| Actor | Responsibility |
|---|---|
| Platform Admin / authorized provisioning operator | Approves device enrollment and exceptional recovery according to platform policy |
| Tenant Admin | Registers and manages descriptive device metadata within its tenant; cannot issue or verify certificates |
| Device | Generates key pair/CSR, protects private key, requests enrollment, proves possession |
| Enrollment service | Validates enrollment authorization and issues a bounded enrollment transaction |
| Certificate Authority | Signs approved CSRs and maintains CA key custody |
| Device Registry | Stores certificate metadata and device/assignment/lifecycle state |
| Certificate verifier | Validates chain, identity, validity, policy, and registry binding |
| Mosquitto integration | Uses verified transport identity and current authorization to admit MQTT sessions |

## Proposed provisioning flow

This flow is a target design; implementation details are subject to the M5.2.0 proof of concept.

1. **Device registration:** an authorized tenant administrator registers a device in the Device Registry. The device enters the existing pending-registration lifecycle.
2. **Enrollment authorization:** a trusted platform-controlled process approves enrollment and issues a short-lived, single-use enrollment authorization bound to the device identity and intended tenant assignment. Tenant registration alone does not create a trusted certificate.
3. **Key generation:** the device generates its own key pair locally. Where supported, use a secure element or hardware-backed key storage. The private key never leaves the device.
4. **CSR submission:** the device submits a certificate signing request and proves possession of the corresponding private key through the authenticated enrollment protocol.
5. **Policy validation:** the enrollment service verifies the enrollment authorization, device state, active assignment, CSR public-key parameters, requested identity, and anti-replay constraints.
6. **Certificate issuance:** the CA signs a certificate containing a stable device identity and narrowly scoped client-authentication usage. The certificate must not grant authority based on an unverified tenant value supplied by the device.
7. **Registry attachment:** the trusted verifier validates the issued certificate and attaches only certificate metadata to the matching `DeviceCredential` record. No private key is stored.
8. **Activation:** the credential becomes usable only through the existing trusted activation boundary, after the device has an active assignment and the credential is valid and verified.
9. **MQTT connection:** the device connects to the dedicated mTLS listener. Broker integration maps the verified certificate identity to the device principal and checks current registry authorization.
10. **Audit:** enrollment, issuance, verification, activation, failure, and subsequent lifecycle changes produce correlated audit events without logging secrets.

## M5.2.1-A2 software slice and limits

A2/A2.1 implement platform-admin-only enrollment authorization for an eligible device with an active tenant assignment, a 15-minute one-time bearer grant (digest only in storage), strict CSR proof/profile checks, a durable tenant-scoped issuance intent, stable issuer and revocation references, and a CA-neutral issuer/reconciliation interface. `suspended`, `revoked`, and `retired` devices are rejected at grant creation, CSR consumption/replay, issuer submission, post-response certificate validation, and credential binding; the exact authorization assignment is rechecked at those security boundaries. An exact CSR/idempotency replay returns the same intent only while still eligible; changed submissions are rejected. The public CSR endpoint does not accept a private key. See the [A2 milestone and operator recovery boundary](../milestones/m5-2-1-a2-secure-enrollment.md) and [A2.1 recovery runbook](../security/device-enrollment-recovery-runbook.md).

The expected CSR/certificate identity is an ECDSA P-256 key, ECDSA-SHA256, a subject with only CN equal to the immutable device UUID, and exactly one matching `urn:supa:device:{device_id}` URI SAN. Issued leaves must be non-CA, clientAuth-only EKU, digitalSignature-only KeyUsage, key-bound to the CSR, currently valid, and within the active device profile's validity ceiling. The current `supa-device-v1` A3 POC profile is capped at 24 hours by the backend and host validator, while the step-ca adapter caps issuance requests at 23 hours to allow for `notBefore` backdating. A future hardware profile may define a different lifetime only with a matching firmware/host validator policy. A separate configured chain verifier must trust the certificate against pinned anchors.

No CA adapter, trust anchor, background worker, issuer credentials, or production issuance route is configured. An `ISSUED` response must include a matching request reference and issuer-authoritative opaque certificate reference, issuer identity, serial, and SHA-256 fingerprint. A lost/uncertain issuance response remains `unknown` and can only be reconciled with the same stable request reference. Retry is permitted only after an authoritative terminal result proves no certificate exists and no earlier request can still complete, and only while lifecycle and assignment remain eligible; otherwise preserve unknown or reject/quarantine.

If a certificate is authoritatively known but fails chain/profile validation, the device becomes ineligible, or metadata binding fails, A2.1 schedules revocation against that exact issuer/certificate reference with one durable revocation idempotency reference. The first revoke is submitted at most once; pending, timeout, transport, and transient outcomes are reconciled with the same references. `revoked` requires authoritative confirmation; a rejected/indeterminate operation remains quarantined/unknown. Issuance is never retried as a revocation recovery action, and no issuer call is made where exact target evidence is unavailable. This is an internal software workflow, not an operator API, worker, real issuer adapter, or claim of CA/broker revocation propagation. It does not prove that step-ca, Vault PKI, or another candidate provides required issuance/revocation guarantees. Verified metadata uses the existing `attach_device_credential` path and remains pending; no private key is persisted and no lifecycle or activation shortcut is introduced. PostgreSQL RLS and composite tenant/device foreign keys protect the enrollment records. The implementation is software-only and has no physical-device, production CA, MQTT, Phase B, or A3 acceptance.

The A3 POC adds the missing controlled `pending → active` step. `activate_issued_device_credential` requires the exact `BOUND` issuance intent, re-verifies the stored public leaf and chain against the pinned step-ca root, re-validates the device certificate profile and CSR key binding, and compares fingerprint, serial, issuer reference, validity, device, tenant, and active assignment before changing status. A cross-tenant, expired, revoked, quarantined, replayed-with-a-different-intent, or tampered credential is rejected. The activation API and management command are idempotent and audited. This closes the activation blocker for the isolated POC; automatic renewal/rotation (R2) and hardware-attested device identity (R5) remain accepted POC limitations.

## Certificate identity

The M5.2.0 POC tests Mosquitto's `use_identity_as_username true` behavior, which maps the client certificate Common Name (CN) to the broker username. The candidate production CN format is the immutable SUPA device UUID. The test also supplies a forged MQTT CONNECT username and verifies that it does not override the certificate-derived identity. This proves the broker's CN mapping behavior; it does not replace registry verification of certificate serial/fingerprint, credential status, device lifecycle, or active tenant assignment. A URI SAN is not used as the broker username in this mapping path.

Tenant ID should not be the permanent device identity because devices can be released and reassigned. The current tenant is resolved from the registry assignment at authorization time.

## Certificate profile

The exact profile is an implementation decision, but must constrain:
- issuer chain to the configured SUPA device trust hierarchy;
- subject/SAN to the canonical device identity;
- key usage and extended key usage to the intended client-authentication purpose;
- validity interval to an owner-approved operational period;
- public-key algorithm and minimum strength to a supported security baseline;
- serial number and fingerprint to unique, auditable credential metadata.

Certificates must not include unnecessary personal information or broad privileges. Server certificates and device client certificates use separate identities and profiles.

## Renewal and rotation

- Renew before expiry using an authenticated, policy-controlled flow.
- Prefer overlap only for a bounded transition window where both credentials are explicitly tracked.
- Verify the new certificate before switching active use.
- Revoke the old credential after successful rotation and preserve its history.
- A failed renewal must not silently extend an expired credential.
- Device replacement or suspected key compromise requires revocation and reprovisioning, not copying a certificate to another device.

## Revocation and authorization invalidation

Revocation is both a PKI action and an application authorization action.

On credential revocation, device suspension/revocation/retirement, assignment release, or reassignment:
- update the authoritative registry state and append audit history;
- update the CA revocation mechanism (CRL/OCSP or the selected equivalent);
- invalidate broker authorization state;
- terminate or neutralize existing MQTT sessions as required;
- reject future connections and message processing using the old credential;
- ensure reassignment requires a newly provisioned credential before activation.

The selected mechanism must define and test a maximum revocation propagation time. A broker session established before revocation must not retain indefinite publish/subscribe rights. A2.1 records issuer-side revocation evidence only; it does not implement or prove CRL/OCSP distribution, broker cache invalidation, client session termination, or propagation bounds.

For the isolated A3 POC, the broker authorization mechanism is explicit and bounded. A broker-side synchronizer re-renders the current ACTIVE credential bindings and ACL from the Registry, atomically replaces the files, and sends `SIGHUP`. The Mosquitto plugin revalidates every connected client's certificate fingerprint on a one-second tick and force-disconnects clients whose fingerprint is no longer bound or whose certificate has expired. With a five-second synchronization interval, revocation reaches an established session in roughly seven seconds. If propagation fails, the plugin's authorization cache expires after 60 seconds (configurable) and then disconnects every client and denies new connections, so a stale cache cannot preserve revoked access indefinitely. Revoked or expired fingerprints cannot reconnect because authentication is denied and they are removed from the binding map. This is a POC mechanism; CRL/OCSP distribution and the production Registry-to-broker publisher remain open.

## Failure and recovery

- Enrollment tokens are short-lived, single-use, scoped to one device, and protected against replay.
- Unknown, duplicate, expired, or mismatched enrollment requests are rejected and audited.
- CA unavailability prevents new issuance; it does not cause a fallback to self-signed or anonymous device access.
- Registry or authorization unavailability fails closed for new sessions and security-sensitive policy refresh.
- Lost private key means revoke and reprovision; the platform must not recover or reconstruct it.
- Factory reset and hardware replacement require an explicit recovery/re-enrollment procedure.

## Open decisions

- CA software and root/intermediate CA custody model.
- Initial bootstrap trust anchor (manufacturing injection, operator-assisted enrollment, or another controlled method).
- Enrollment transport and one-time authorization delivery.
- Production certificate-to-Registry binding and authorization adapter; the POC validated CN UUID mapping with Mosquitto but did not verify the active DeviceCredential serial/fingerprint against the Registry.
- Certificate lifetime, renewal window, and overlap duration.
- Revocation distribution method, CRL hot reload, and maximum propagation latency.
- Hardware-backed key availability across supported ESP32 variants.
