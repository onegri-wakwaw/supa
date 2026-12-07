# M5.2.1-A2 — Secure Enrollment Vertical Slice

**Status (2026-12-08):** A2 and A2.1 software implementation, local validation, PostgreSQL 17 validation, and final GitHub Actions CI are complete. The final A2.1 commit is `e94a17b0db46f14a0104fd2a001c0da4be793211`; push CI [#47913908824](https://github.com/onegri-wakwaw/supa/actions/runs/47913908824) and PR CI [#47913919703](https://github.com/onegri-wakwaw/supa/actions/runs/47913919703) each completed with all 7 jobs successful. This remains a CA-neutral backend software slice, not production enrollment, real CA issuance, physical-device validation, or Phase B. **ADR-019 remains Proposed; no CA or production operator has been selected.**

## Scope and trust boundary

A platform administrator may create a short-lived, single-use enrollment authorization for a device with an active tenant assignment. The authorization is a 256-bit bearer secret with a 15-minute lifetime. It is returned only in the initial `no-store` response; PostgreSQL stores its SHA-256 digest, never the token. If that response is lost, the token cannot be recovered: use a new authorization key to create a fresh grant after reviewing the previous grant's state. Deliver bearer tokens only over an approved TLS-protected operator/device channel, never in logs, tickets, source control, or this repository.

The unauthenticated CSR endpoint accepts the bearer token and public CSR only. It validates ECDSA proof-of-possession, P-256/secp256r1, ECDSA-SHA256, a subject containing only the immutable device UUID as CN, and exactly one matching `urn:supa:device:{device_id}` URI SAN. It creates a durable intent containing the public CSR, its digest, an idempotency digest, a stable issuer request reference, and a versioned profile identifier. It never accepts or stores a device private key or returns the authorization token on replay. An exact replay of the same authorization, idempotency key, and CSR returns the existing intent; a changed CSR/key is rejected.

The CA-neutral `CertificateIssuer` contract submits and reconciles by the same durable request reference. An `ISSUED` result must also provide the matching request reference and issuer-authoritative issuer identity, opaque certificate reference, serial, and SHA-256 fingerprint; adapters must obtain these from the authoritative issuer record, not infer them from the CSR or trust an unverified leaf. A separate `CertificateChainVerifier` must verify against explicitly configured trust anchors. Issued leaves must bind to the CSR public key and satisfy the device profile: P-256, ECDSA-SHA256 signature, exact CN and URI SAN, clientAuth-only EKU, digitalSignature-only KeyUsage, non-CA leaf, currently valid, and at most 90 days. The software slice contains no concrete issuer, trust-anchor configuration, queue/worker, or production issuance path.

Only verified public certificate metadata is attached through the existing `attach_device_credential` service. The resulting `DeviceCredential` remains `pending`; device lifecycle and activation are unchanged. Existing trusted certificate-verification and lifecycle boundaries remain mandatory before the credential can be used.

## Lifecycle eligibility and revocation recovery (A2.1)

Enrollment eligibility is explicitly limited to device lifecycle states `pending_registration`, `provisioning`, and `active`, together with the exact authorization assignment remaining active for the same tenant and device. `suspended`, `revoked`, and `retired` devices are rejected. Lifecycle and exact-assignment eligibility are rechecked at authorization creation, token consumption/replay, before issuer submission, after issuer responses/reconciliation, and before credential binding. A state or assignment change during an external issuance operation prevents binding.

The issuer contract includes `issue()`, `reconcile()`, `revoke()`, and `reconcile_revocation()`. Revocation is targeted only at an issuer-authoritatively identified certificate, using durable issuer/certificate references and one stable revocation reference. Unknown issuance is reconciled before any revocation attempt; no certificate is revoked based on an assumption or guessed identity. Revocation submission and reconciliation are retry-safe and preserve the exact target.

A pending or ambiguous revocation result remains pending/unknown and is reconciled using the same references. `revoked` requires matching authoritative issuer confirmation and bounded evidence. Definitive rejection, missing/inconsistent target evidence, or an outcome that cannot safely be resolved is quarantined for operator intervention. Issued-but-unbound certificates remain unauthorized by SUPA; no credential is activated, no replacement issuance is attempted as recovery, and no CA/broker propagation is inferred.

See the [A2.1 issuer recovery runbook](../security/device-enrollment-recovery-runbook.md) for the software-state stop/reconcile rules.

## Durable states and operator recovery

| State | Meaning and allowed next action |
|---|---|
| `ready` | Durable request has not been submitted, or an authoritative reconciliation established no certificate exists and no earlier request can still complete. A worker may submit with the same stable request reference. |
| `submitting` | A submission lease is active. Concurrent workers do not submit or reconcile until the lease expires. |
| `unknown` | Submission/reconciliation outcome is ambiguous. Reconcile using the same stable reference only; never blindly resubmit. |
| `issued` | A chain-verified, profile-checked certificate's public metadata and exact issuer reference are durable, but no registry credential is bound yet. The binder rechecks lifecycle and the exact active tenant assignment while holding their rows locked. |
| `bound` | Verified metadata is attached to one pending `DeviceCredential`. No activation occurred. |
| `revocation_pending` | An issued certificate cannot safely be bound, or eligibility changed. The durable issuer identity, certificate reference, serial/fingerprint, and one stable revocation reference are retained. If submission has not started, request revocation once; after submission, only reconcile. |
| `revocation_unknown` | Revocation may or may not have completed. Reconcile the same issuer/certificate/revocation references; never blindly submit another revoke or issue request. |
| `revoked` | The issuer authoritatively confirmed revocation. This is a recovery terminal state, not a credential binding or activation success. |
| `rejected` | Issuer gave an authoritative terminal issuance rejection, or a pre-issuance lifecycle/assignment check failed; this authorization/intent is not reused. |
| `quarantined` | Issuer/certificate identity is not authoritative enough to target, reconciliation is inconsistent, or issuer definitively rejects revocation. Preserve evidence for operator reconciliation; do not retry issuance or claim revocation. |

A timeout, connection loss, worker crash, or invalid/ambiguous issuance lookup must leave the request `unknown`. A CA adapter may report `definitively_not_issued` only when it can authoritatively establish that no certificate was issued **and** no prior request can still complete. Only then may reconciliation return an eligible intent to `ready`; a later worker call can submit again with the same request reference. If lifecycle or the exact assignment became ineligible, even authoritative no-issuance evidence ends the intent as rejected rather than permitting a retry. A vendor API that cannot provide this guarantee is not a conforming adapter. Never infer “not issued” from a timeout, empty local record, or inability to query the issuer.

Before issuing, after an issuer response, immediately before certificate validation/binding, and when replaying a consumed authorization, the service rechecks that the device is eligible and that the authorization's exact assignment remains active for the same tenant/device. If a certificate exists after that boundary becomes invalid, or its chain/profile cannot safely be bound, the service schedules exact-certificate revocation only when the issuer provided an authoritative target. `revoke()` is submitted once using a persistent revocation reference. Each response must echo the exact issuer, certificate, and revocation references; `confirmed` also requires a bounded authoritative evidence reference. A pending or ambiguous response leads only to `reconcile_revocation()` with that same reference; transient errors normalize to unknown. Only authoritative `definitively_not_submitted` reconciliation permits a new first revoke submission with the same reference. `revoked` is recorded only on matching authoritative confirmation. A definitive revoke rejection is quarantined. Missing/inconsistent target evidence is quarantined without a CA call. No replacement issuance is attempted as recovery.

The status endpoint returns redacted intent/metadata fields to platform administrators scoped to the tenant, including certificate/revocation references, recovery state, and confirmation time. It does not expose the CSR, token digest, private key, or bearer token. Audit events retain actor, tenant, request correlation ID, stable request/revocation references, and transition outcome without secrets. The recovery service/API boundary is internal; this slice adds no operator-facing revocation endpoint or scheduled worker.

## API surface

- `POST /api/v1/platform/tenants/{tenant_id}/devices/{device_id}/enrollment-authorizations/` — authenticated platform administrator only; requires `Idempotency-Key`; returns the token once with `Cache-Control: no-store`.
- `POST /api/v1/device-enrollment/submissions/` — public entry point protected by the high-entropy one-time bearer token; requires `Idempotency-Key`; accepts only token and CSR PEM.
- `GET /api/v1/platform/tenants/{tenant_id}/device-issuance-intents/{intent_id}/` — authenticated platform administrator only; tenant-scoped redacted status.

TLS termination, token delivery, rate limiting, worker scheduling, production secrets, issuer provisioning, trust-anchor lifecycle, retention, renewal, CRL/OCSP or broker revocation propagation, and production incident procedures remain deployment/operator decisions. See the [A2.1 issuer recovery runbook](../security/device-enrollment-recovery-runbook.md). No endpoint invokes a real CA in this slice.

## Tenant and persistence controls

Both new tenant-owned tables include a tenant key, ENABLE/FORCE PostgreSQL RLS, and tenant-local `USING`/`WITH CHECK` policy. Composite foreign keys additionally reject an authorization whose tenant/device do not match its assignment, an issuance intent whose tenant/device do not match its authorization, and a bound credential belonging to a different device. ORM access binds tenant context; device-row reads use the existing narrow `device_row_scope`. The restricted-runtime CI check exercises missing-context denial, cross-tenant reads/writes, and mismatched related-row rejection. No platform-admin RLS bypass is introduced.

## Explicit non-goals and acceptance boundary

- No CA product or production signing key, root/intermediate trust anchor, CA-specific revocation mechanism, production operator procedure, or revocation propagation guarantee is selected. Step-ca and Vault PKI remain unselected candidates; an API surface alone is not proof of safe idempotent issuance/revocation reconciliation.
- No real CA request, token use with a real device, certificate installation, MQTT connection, hardware flash/reset, ESP32 security/eFuse change, A3, or Phase B is authorized or claimed.
- The Lab-safe USB-UART workflow remains separate from BLE Security 2/PoP. This backend slice does not repair or validate the Android provisioning/logging concern.
- Empty NVS, application cleanup, or a public CSR do not prove that private material is absent from RAM, drivers, PHY/system state, or all flash.

## Validation evidence

Local validation on the A2.1 worktree (software-only; not physical-device evidence):

- A2 baseline: 63 backend/webapp tests; PostgreSQL 17 migrations and RLS integration passed before A2.1.
- A2.1 final local validation: full backend/webapp suite **153 passed, 1 skipped**; full-backend Ruff, backend bytecode compilation, Django system check, migration-drift check, and `git diff --check` passed.
- Fresh isolated PostgreSQL 17 validation: all migrations through `0008_enrollment_revocation_recovery` applied successfully; restricted-runtime RLS integration passed, including tenant isolation and mismatched related-row writes. Full suite against PostgreSQL: **153 passed, 1 skipped**.
- Focused enrollment recovery suite: **31 passed**, including lifecycle/assignment changes, exact certificate identity, unknown/pending/rejected/not-submitted revocation outcomes, authoritative evidence requirements, and independent-connection lease contention. SQLite test contention is service-path coverage only; PostgreSQL RLS/schema integration was separately tested above.
- Final GitHub Actions push workflow: [#47913908824](https://github.com/onegri-wakwaw/supa/actions/runs/47913908824) — **7/7 jobs passed**.
- Final GitHub Actions pull-request workflow: [#47913919703](https://github.com/onegri-wakwaw/supa/actions/runs/47913919703) — **7/7 jobs passed**.

No CA, hardware, MQTT, activation, Phase B, or A3 validation is claimed. PR #13 remains Draft, open, and unmerged.
