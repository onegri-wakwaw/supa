# M5.2.1-A2 — Secure Enrollment Vertical Slice

**Status (2026-12-07):** software implementation and local validation complete; CI verification pending. This is a CA-neutral backend slice, not production enrollment, real CA issuance, physical-device validation, or Phase B. **ADR-019 remains Proposed; no CA or production operator has been selected.**

## Scope and trust boundary

A platform administrator may create a short-lived, single-use enrollment authorization for a device with an active tenant assignment. The authorization is a 256-bit bearer secret with a 15-minute lifetime. It is returned only in the initial `no-store` response; PostgreSQL stores its SHA-256 digest, never the token. If that response is lost, the token cannot be recovered: use a new authorization key to create a fresh grant after reviewing the previous grant's state. Deliver bearer tokens only over an approved TLS-protected operator/device channel, never in logs, tickets, source control, or this repository.

The unauthenticated CSR endpoint accepts the bearer token and public CSR only. It validates ECDSA proof-of-possession, P-256/secp256r1, ECDSA-SHA256, a subject containing only the immutable device UUID as CN, and exactly one matching `urn:supa:device:{device_id}` URI SAN. It creates a durable intent containing the public CSR, its digest, an idempotency digest, a stable issuer request reference, and a versioned profile identifier. It never accepts or stores a device private key or returns the authorization token on replay. An exact replay of the same authorization, idempotency key, and CSR returns the existing intent; a changed CSR/key is rejected.

The CA-neutral `CertificateIssuer` contract submits and reconciles by the same durable request reference. A separate `CertificateChainVerifier` must verify against explicitly configured trust anchors. Issued leaves must bind to the CSR public key and satisfy the device profile: P-256, ECDSA-SHA256 signature, exact CN and URI SAN, clientAuth-only EKU, digitalSignature-only KeyUsage, non-CA leaf, currently valid, and at most 90 days. The software slice contains no concrete issuer, trust-anchor configuration, queue/worker, or production issuance path.

Only verified public certificate metadata is attached through the existing `attach_device_credential` service. The resulting `DeviceCredential` remains `pending`; device lifecycle and activation are unchanged. Existing trusted certificate-verification and lifecycle boundaries remain mandatory before the credential can be used.

## Durable states and operator recovery

| State | Meaning and allowed next action |
|---|---|
| `ready` | Durable request has not been submitted, or an authoritative reconciliation established no certificate exists and no earlier request can still complete. A worker may submit with the same stable request reference. |
| `submitting` | A submission lease is active. Concurrent workers do not submit or reconcile until the lease expires. |
| `unknown` | Submission/reconciliation outcome is ambiguous. Reconcile using the same stable reference only; never blindly resubmit. |
| `issued` | A chain-verified, profile-checked certificate's public metadata is durable. The idempotent binder may attach the pending registry credential. |
| `bound` | Verified metadata is attached to one pending `DeviceCredential`. No activation occurred. |
| `rejected` | Issuer gave an authoritative terminal rejection; this authorization/intent is not reused. |
| `quarantined` | Inconsistent reconciliation, invalid certificate, changed assignment/device state, or binding failure needs operator investigation. Do not retry issuance automatically. |

A timeout, connection loss, worker crash, or invalid/ambiguous lookup result must leave the request `unknown`. A CA adapter may report `definitively_not_issued` only when it can authoritatively establish that no certificate was issued **and** no prior request can still complete. Only then may reconciliation return the intent to `ready`; a later worker call can submit again with the same request reference. A vendor API that cannot provide this guarantee is not a conforming adapter. Never infer “not issued” from a timeout, empty local record, or inability to query the issuer.

The status endpoint returns redacted intent/metadata fields to platform administrators scoped to the tenant. It does not expose the CSR, token digest, private key, or bearer token. Audit events record authorization, submission, issue/reconciliation, binding, rejection, and quarantine transitions without secrets.

## API surface

- `POST /api/v1/platform/tenants/{tenant_id}/devices/{device_id}/enrollment-authorizations/` — authenticated platform administrator only; requires `Idempotency-Key`; returns the token once with `Cache-Control: no-store`.
- `POST /api/v1/device-enrollment/submissions/` — public entry point protected by the high-entropy one-time bearer token; requires `Idempotency-Key`; accepts only token and CSR PEM.
- `GET /api/v1/platform/tenants/{tenant_id}/device-issuance-intents/{intent_id}/` — authenticated platform administrator only; tenant-scoped redacted status.

TLS termination, token delivery, rate limiting, worker scheduling, production secrets, issuer provisioning, trust-anchor lifecycle, retention, renewal, revocation propagation, and incident procedures remain deployment/operator decisions. No endpoint invokes a real CA in this slice.

## Tenant and persistence controls

Both new tenant-owned tables include a tenant key, ENABLE/FORCE PostgreSQL RLS, and tenant-local `USING`/`WITH CHECK` policy. Composite foreign keys additionally reject an authorization whose tenant/device do not match its assignment, an issuance intent whose tenant/device do not match its authorization, and a bound credential belonging to a different device. ORM access binds tenant context; device-row reads use the existing narrow `device_row_scope`. The restricted-runtime CI check exercises missing-context denial, cross-tenant reads/writes, and mismatched related-row rejection. No platform-admin RLS bypass is introduced.

## Explicit non-goals and acceptance boundary

- No CA product or production signing key, root/intermediate trust anchor, operator procedure, renewal or revocation mechanism is selected. Step-ca and Vault PKI remain unselected candidates; an API surface alone is not proof of safe idempotent reconciliation.
- No real CA request, token use with a real device, certificate installation, MQTT connection, hardware flash/reset, ESP32 security/eFuse change, A3, or Phase B is authorized or claimed.
- The Lab-safe USB-UART workflow remains separate from BLE Security 2/PoP. This backend slice does not repair or validate the Android provisioning/logging concern.
- Empty NVS, application cleanup, or a public CSR do not prove that private material is absent from RAM, drivers, PHY/system state, or all flash.

## Validation evidence

Local validation on the A2 worktree (software-only; not physical-device evidence):

- `python -m pytest -c backend/pytest.ini backend/platform_core/tests backend/webapp/test_webapp.py` — **63 passed**.
- `ruff check backend`, `python -m compileall -q backend`, and `git diff --check` — passed.
- `python backend/manage.py check` — no issues; `python backend/manage.py makemigrations --check --dry-run` — no changes detected.
- PostgreSQL 17 disposable-container validation: applied all migrations and ran `backend/scripts/check_postgres_rls.py` under the restricted `supa_runtime` role — **passed**, including cross-tenant read/write denial and mismatched tenant/device foreign-key checks for both enrollment tables.
- Targeted assignment-change tests confirm release before issuer submission prevents any issuer call, and release during issuer execution quarantines the verified result rather than binding it.

The CI workflow has not yet been rerun for this A2 head. No CA, hardware, MQTT, activation, Phase B, or A3 validation is claimed. PR #13 must remain Draft, open, and unmerged.