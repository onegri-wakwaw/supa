# M5.2.1 A3 — Positive-Path Enrollment Preflight

**Status (2026-12-09):** The backend enrollment flow is proven end-to-end in an
isolated, disposable test environment using the **real** `StepCaIssuer` adapter
wired to an **in-process synthetic CA**. No ESP32 hardware, no user CA, and no
production credential were involved. Negative-path security tests prove invalid
tokens/CSRs/identities never bind a credential. Physical ESP32 steps remain
**NOT RUN — HARDWARE REQUIRED**.

**Branch:** `feat/m5.2.1-phase-a-esp32-poc`
**Starting commit:** `c79d8e8`
**PR #13:** open, unmerged (unchanged).

## 1. Scope and safety boundary

| Allowed | Performed |
|---|---|
| Django test database (disposable) | ✅ |
| Ephemeral in-process root key + device keys | ✅ |
| Real step-ca adapter code, mocked HTTP transport | ✅ |
| Dedicated PostgreSQL RLS check in a throwaway container | ✅ |

| Forbidden | Observed |
|---|---|
| Reading/printing `.env` secrets | ✅ not done |
| Committing secrets | ✅ none |
| Changing the user's local CA / step-ca / Caddy | ✅ not changed |
| Enrolling a real device or activating a real credential | ✅ none |
| Serial commands, flashing, erase, reset, eFuse | ✅ none |
| Merge to `main` / merge PR #13 | ✅ not done |

## 2. Positive-path enrollment flow (as proven)

```
[Platform Admin session]
  1. POST /api/v1/platform/tenants/{tid}/devices/{did}/enrollment-authorizations/
     -> 201 {authorization_id, enrollment_token (supa1.*), expires_at}   (15-min lifetime)
[Device / anonymous, token-scoped]
  2. generate ephemeral P-256 key + CSR (CN=device UUID, SAN=urn:supa:device:<uuid>)
  3. POST /api/v1/device-enrollment/submissions/  {enrollment_token, csr_pem}
        Idempotency-Key: <unique>
     -> 202 {intent_id, status=ready, csr_sha256}
  4. worker: process_issuance_intent(tenant, intent, StepCaIssuer, StepCaTrustVerifier)
        -> CA signs CSR
        -> backend validates issued certificate profile (CN/SAN/EKU/KeyUsage/key match/validity)
        -> binds a PENDING DeviceCredential
        -> intent status = bound
  5. POST /api/v1/device-enrollment/submissions/{intent_id}/certificate-chain/
     -> 200 {intent_id, device_id, certificate_pem, chain_pem[], certificate_fingerprint}
```

The credential is bound as **pending**, not active. Activation still requires a
trusted `DeviceCertificateVerifier` at a later boundary
(`activate_device_credential`), which is out of scope for A3 enrollment.

## 3. Test fixtures and isolation

Both integration modules build their own fixtures on the Django test database
(rolled back per test), so no data persists and no real tenant/device is touched.

- Tenant: randomly-slugged `Tenant(status=active)`.
- Platform admin: `User` + `UserPlatformRole(platform_admin)`.
- Tenant admin: `User` + `Membership(tenant_admin)`.
- Device: `register_device(...)` → `pending_registration` + active assignment.
- Keys/CSRs: generated in-test with `cryptography` (`ec.SECP256R1`), never serialized to disk.
- CA: `InProcessStepCa` holds an **ephemeral in-memory** P-256 root; it writes only
  the public root PEM to `tmp_path` for `StepCaConfig`/`StepCaTrustVerifier`.
- Journal: `StepCaJournal` in `tmp_path`, mode `0600`.

The in-process CA implements the step-ca HTTP contract used by `StepCaIssuer`:

- `POST /1.0/sign` → `201 {crt, ca, certChain:[leaf, root]}`, signing the exact
  submitted CSR with the synthetic root (ECDSA-SHA256).
- `POST /1.0/revoke` → `200 {status:"ok"}`.

It reuses the **real** adapter for token generation (via injected
`command_runner`), request building, response parsing, journaling, chain
assembly, and the **real** `StepCaTrustVerifier` for chain validation.

## 4. Positive-path test results

`backend/platform_core/tests/test_enrollment_positive_path.py` — **8 passed**

| Test | What it proves |
|---|---|
| `test_positive_path_enrollment_end_to_end` | Full authorize → submit → issue → retrieve → profile validation |
| `test_submission_idempotency_replay_returns_same_intent` | Replay with same key returns identical intent; no duplicate intent |
| `test_token_cannot_be_reused_for_a_different_device_intent` | Token refuses a different device's CSR; foreign intent chain is 404 |
| `test_real_adapter_ambiguous_signing_is_fail_closed` | Ambiguous CA outcome → UNKNOWN; no credential; reconcile stays UNKNOWN |
| `test_real_adapter_replay_is_idempotent_without_duplicate_credential` | Completed issuance replays from journal; one CA call, one credential |
| `test_cross_tenant_enrollment_is_denied` | Authorizing a device under a foreign tenant → 404, no credential |
| `test_platform_admin_required_for_authorization` | Tenant admin cannot create enrollment authorization (403) |
| `test_consumed_token_cannot_replay_and_expired_authorization_blocks_retrieval` | Consumed token replay refused; expired authorization blocks chain retrieval |

### Certificate validation performed on the issued leaf

| Check | Assertion |
|---|---|
| Fingerprint | Response `certificate_fingerprint` == SHA-256(leaf) == bound credential fingerprint |
| Serial | Leaf serial == bound credential serial |
| CN | Single CN == immutable device UUID |
| SAN | Exactly one URI `urn:supa:device:<device_id>` |
| EKU | Exactly `[clientAuth]` |
| KeyUsage | `digitalSignature` only; all other bits false |
| Public key | Leaf SPKI == CSR SPKI; key is EC P-256 |
| Chain | Terminates at the pinned synthetic root; `StepCaTrustVerifier.verify_chain` == True |
| Credential status | Bound as `pending` (never auto-active) |
| Private key | No `PRIVATE KEY` in any API payload |

## 5. Negative-path security tests

`backend/platform_core/tests/test_enrollment_negative_path.py` — **12 passed**

| Test | Expectation | No-credential assertion |
|---|---|---|
| Wrong token | 400/403 | ✅ |
| Tampered token | 400/403 | ✅ |
| Expired token | 400/403 | ✅ |
| Consumed token replay | 400/403 after 202 | ✅ (only 1 intent) |
| Token for another device | 400/403 | ✅ |
| CSR with wrong CN | 400/403 | ✅ |
| CSR with wrong SAN | 400/403 | ✅ |
| CSR unsupported signature (RSA) | 400/403 | ✅ |
| CSR unsupported key type (P-384 + SHA256) | 400/403 | ✅ |
| Idempotency-key conflict across authorizations | 400/409 | ✅ (only 1 intent) |
| Cross-tenant authorization | 404 | ✅ (no rows in foreign tenant) |
| Chain retrieval with wrong intent / mismatched token | 404 | ✅ |

Every negative test asserts no `DeviceCredential` and (where relevant) no extra
`DeviceIssuanceIntent` is created for the invalid identity/assignment.

## 6. Lifecycle and failure recovery

| Property | Evidence |
|---|---|
| Intent is not marked issued before certificate validation | Intent is `ready` after submission; only becomes `bound` after `process_issuance_intent` validates the leaf (`test_positive_path_enrollment_end_to_end`, `test_real_adapter_ambiguous_signing_is_fail_closed`) |
| Non-conforming certificate is not activated | Invalid profile → `_schedule_revocation` / REVOKED; credential never created (existing `test_definitive_rejection_and_invalid_certificate_never_bind_credentials`, plus profile checks here) |
| Retry does not duplicate credentials | Journal replay returns same cert; one credential (`test_real_adapter_replay_is_idempotent_without_duplicate_credential`) |
| Ambiguous outcome reconciled through existing mechanism | Real adapter → UNKNOWN, fail-closed; `reconcile` returns UNKNOWN for `submitting` journal state (`test_real_adapter_ambiguous_signing_is_fail_closed`) |
| Token cannot be reused after consumption | Consumed token + new key → 400/403 (`test_consumed_token_cannot_replay...`) |
| Failure does not leave credential active | Bound credential stays `pending`; ambiguous/invalid paths create no credential |

The lifecycle design was **not changed**; these tests exercise the existing
fail-closed states (`ready → submitting → unknown/issued → bound`, with
revocation/quarantine recovery).

## 7. Firmware contract consistency

Re-compared `firmware/m5_2_1_phase_a/tools/send_a3_live_session.py`,
`lab_a3_protocol.c`, and backend serializers/endpoints. No protocol change made.

| Contract element | Backend | Firmware helper | Result |
|---|---|---|---|
| Submit URL/method | `POST /api/v1/device-enrollment/submissions/` | same | Match |
| Submit body | `{enrollment_token, csr_pem}` | same | Match |
| Submit response | `202 {intent_id, status, csr_sha256}` | validates `csr_sha256` | Match |
| Chain URL/method | `POST .../submissions/{intent_id}/certificate-chain/` | same | Match |
| Chain body | `{enrollment_token}` | same | Match |
| Chain response | `{intent_id, device_id, certificate_pem, chain_pem[], certificate_fingerprint}` | validates id/device/fingerprint | Match |
| CSR profile | P-256, ECDSA-SHA256, CN=UUID, single URI SAN | device emits same | Match |
| Frames | n/a | `CERT|LEAF`, `CERT|CHAIN`(≤2), `CERT|ROOT`, `CERT|BROKER`, `BROKER`, `TOPICS`, `COMMIT` | Match |

**Chain bound (resolved by ADR-020):** the backend issuance path now enforces
`MAX_DEVICE_CHAIN_CERTIFICATES = 3` (root + up to 2 intermediates), matching the
A3 firmware frames/helper. A wider chain is rejected fail-closed (scheduled for
revocation, never bound). See
[ADR-020](../architecture/decisions/ADR-020-a3-certificate-chain-bounds.md). The
generic model storage ceiling remains 5 for future non-A3 use.

## 8. Mock vs real step-ca boundary

| Aspect | Proven here | Not proven here |
|---|---|---|
| Adapter request building, parsing, journaling, chain assembly | ✅ real code | — |
| Chain trust verification | ✅ real `StepCaTrustVerifier` | — |
| Certificate profile validation | ✅ real backend validators | — |
| Signing by an actual step-ca process | ❌ (in-process synthetic signer) | Covered by CI job `step-ca-poc` via `exercise_adapter.py` against a disposable step-ca |
| Network TLS to a real step-ca | ❌ | CI `step-ca-poc` |
| Physical ESP32 key / CSR | ❌ | Requires hardware |

The synthetic CA signs with the same algorithm/profile the real step-ca template
enforces, so profile and adapter logic are exercised faithfully; only the
transport-to-a-running-CA and the signing key custody differ. Real step-ca
adapter behavior is separately exercised in CI against `smallstep/step-ca:0.30.2`.

## 9. Still requires physical ESP32 (NOT RUN — HARDWARE REQUIRED)

- Capturing a live device-generated CSR over USB-UART and submitting it.
- Installing the returned certificate on-device and retaining the RAM private key.
- ESP32 → Mosquitto mTLS with the issued certificate and Registry-rendered ACL.
- 180-second live-session deadline behavior and RAM-key loss on timeout.
- Physical denial cases (cross-device/cross-tenant MQTT pub/sub).
- Revocation propagation to an active physical MQTT session.

## 10. Commands and actual results

```bash
# Ruff
.venv/bin/ruff check backend/
# All checks passed!

# Full backend suite (what CI runs)
.venv/bin/pytest -c backend/pytest.ini backend/platform_core/tests backend/webapp/test_webapp.py -q
# 116 passed

# Positive path
.venv/bin/pytest backend/platform_core/tests/test_enrollment_positive_path.py -v
# 8 passed

# Negative path
.venv/bin/pytest backend/platform_core/tests/test_enrollment_negative_path.py -v
# 12 passed

# Firmware host tests
.venv/bin/pytest firmware/m5_2_1_phase_a/tools/ -q
# 103 passed, 1 skipped, 42 subtests passed

# PostgreSQL RLS (throwaway container on :55433, lab DB untouched)
docker run -d --rm --name supa-rls-check -e POSTGRES_DB=supa \
  -e POSTGRES_USER=supa_admin -e POSTGRES_PASSWORD=ci-admin-password \
  -p 55433:5432 postgres:18.7
DJANGO_DB_ENGINE=django.db.backends.postgresql POSTGRES_DB=supa \
  POSTGRES_USER=supa_admin POSTGRES_PASSWORD=ci-admin-password \
  POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=55433 SUPA_RUNTIME_DB_PASSWORD=ci-runtime-password \
  .venv/bin/python backend/manage.py migrate --noinput
DJANGO_DB_ENGINE=django.db.backends.postgresql POSTGRES_DB=supa \
  POSTGRES_USER=supa_admin POSTGRES_PASSWORD=ci-admin-password \
  POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=55433 SUPA_RUNTIME_DB_PASSWORD=ci-runtime-password \
  .venv/bin/python backend/scripts/check_postgres_rls.py
# PostgreSQL RLS integration checks passed.
docker rm -f supa-rls-check

# HTTPS reachability/rejection smoke test (running lab)
python infrastructure/a3-lab/smoke_test.py \
  --api-base-url https://supa-api.home.arpa:8443 \
  --ca-file /tmp/caddy-local-root.crt
# 6 passed, 0 failed, 2 not run
```

## 11. Result summary

| Category | Result |
|---|---|
| Positive-path enrollment (isolated) | **PASS** |
| Certificate profile validation | **PASS** |
| Negative-path security tests | **PASS** |
| Idempotency / replay / token single-use | **PASS** |
| Failure recovery (fail-closed on ambiguity) | **PASS** |
| Tenant isolation / PostgreSQL RLS | **PASS** |
| Firmware host tests | **PASS** |
| HTTPS reachability & rejection smoke | **PASS** |
| Real step-ca process (network) | **PASS via CI job** (`step-ca-poc`); **NOT RUN locally** |
| Physical ESP32 enrollment / mTLS | **NOT RUN — HARDWARE REQUIRED** |
| Android BLE Security 2 provisioning | **NOT RUN — HARDWARE REQUIRED** |

## 12. Recommendations / next steps

1. Keep PR #13 open; this work only adds tests and documentation.
2. Next physical gate: run the A3 live session on a real board (see the A3
   physical runbook) — still HARDWARE REQUIRED.
3. Decide (separate ADR) whether to constrain issuance to ≤3 chain certificates
   for the A3 firmware profile, or raise the firmware chain bound.
4. Before any production CA decision, close the open ADR-019 items
   (trust anchors, key custody, enrollment authorization).