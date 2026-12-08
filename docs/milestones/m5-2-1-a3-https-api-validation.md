# M5.2.1 A3 — HTTPS API Endpoint Validation Report

**Status (2026-12-09):** HTTPS API endpoint validation completed for the isolated A3 lab environment. The Caddy TLS termination, DNS resolution, and Django API routing have been verified. Backend API endpoints for device enrollment, certificate issuance, and device management have been inspected against the firmware A3 protocol contract. The smoke test script is available and passing.

**Branch:** `feat/m5.2.1-phase-a-esp32-poc` (commit `2b8c5e3`)

## Environment

| Component | Value |
|---|---|
| API Base URL | `https://supa-api.home.arpa:8443` |
| Caddy CA Root | `/tmp/caddy-local-root.crt` (also `~/.local/state/supa/a3-lab/api-root.crt`) |
| DNS | `supa-api.home.arpa` → `192.168.1.8` (via `/etc/hosts`) |
| Caddy Listener | `192.168.1.8:8443` (private LAN only) |
| Django Upstream | `127.0.0.1:8000` (loopback only) |
| TLS Verification | Enforced (no `verify=False`, no `curl -k`) |

## Trust Anchor Separation

Two distinct trust anchors are maintained:

| Trust Anchor | Purpose | File Location | Scope |
|---|---|---|---|
| **Caddy Local Root CA** | HTTPS API server certificate validation | `/tmp/caddy-local-root.crt` / `~/.local/state/supa/a3-lab/api-root.crt` | API transport only. Firmware validates this for HTTPS API calls. |
| **step-ca Root CA** | Device identity PKI (mTLS certificates) | `infrastructure/pki/step-ca/poc/state/certs/root_ca.crt` | Device certificate chain validation. Not used for HTTPS API. |

**Critical:** These are never mixed. The firmware's `send_a3_live_session.py` uses `--api-ca-file` for the Caddy root and `--root` for the step-ca device root.

## Actual API Endpoint Matrix

All endpoints are under `/api/v1/` prefix.

### Device Enrollment (A3-relevant)

| Endpoint | Method | Auth | Function | Status |
|---|---|---|---|---|
| `/device-enrollment/submissions/` | POST | None (token in body) | Submit CSR with one-time enrollment token; returns `intent_id` | ✅ Implemented |
| `/device-enrollment/submissions/<intent_id>/certificate-chain/` | POST | None (token in body) | Token-scoped retrieval of issued certificate chain | ✅ Implemented |

### Platform Admin Enrollment Management

| Endpoint | Method | Auth | Function | Status |
|---|---|---|---|---|
| `/platform/tenants/<tenant_id>/devices/<device_id>/enrollment-authorizations/` | POST | Platform Admin (session) | Create 15-min enrollment authorization; returns one-time token | ✅ Implemented |
| `/platform/tenants/<tenant_id>/device-issuance-intents/<intent_id>/` | GET | Platform Admin (session) | Get issuance intent status | ✅ Implemented |
| `/platform/tenants/<tenant_id>/device-issuance-intents/<intent_id>/certificate-chain/` | GET | Platform Admin (session) | Get issued certificate chain (full) | ✅ Implemented |

### Device Registry (Tenant-scoped)

| Endpoint | Method | Auth | Function | Status |
|---|---|---|---|---|
| `/devices/` | GET | Tenant member (session) | List assigned devices | ✅ Implemented |
| `/devices/` | POST | Tenant admin (session) | Register new device | ✅ Implemented |
| `/devices/<device_id>/` | GET | Tenant member (session) | Get device details | ✅ Implemented |
| `/devices/<device_id>/` | PATCH | Tenant admin (session) | Update device metadata | ✅ Implemented |
| `/devices/<device_id>/lifecycle/<action>/` | POST | Tenant admin (session) | Lifecycle transition (provisioning/suspend/reactivate/revoke/retire) | ✅ Implemented |
| `/devices/<device_id>/assignments/` | GET | Tenant member (session) | Assignment history | ✅ Implemented |
| `/devices/<device_id>/assignments/release/` | POST | Tenant admin (session) | Release device assignment | ✅ Implemented |
| `/devices/<device_id>/credentials/` | GET | Tenant member (session) | List device credentials | ✅ Implemented |
| `/devices/<device_id>/credentials/` | POST | Tenant admin (session) | Attach certificate credential | ✅ Implemented |
| `/devices/<device_id>/credentials/<credential_id>/revoke/` | POST | Tenant admin (session) | Revoke credential | ✅ Implemented |
| `/devices/<device_id>/capabilities/` | GET | Tenant member (session) | List capabilities | ✅ Implemented |
| `/devices/<device_id>/capabilities/<capability_code>/` | PUT | Tenant admin (session) | Update capability | ✅ Implemented |

### Platform Admin Device Registry

| Endpoint | Method | Auth | Function | Status |
|---|---|---|---|---|
| `/platform/devices/` | GET | Platform Admin (session) | Platform-wide device registry | ✅ Implemented |
| `/platform/tenants/<tenant_id>/devices/` | GET | Platform Admin (session) | List tenant's devices | ✅ Implemented |
| `/platform/tenants/<tenant_id>/devices/` | POST | Platform Admin (session) | Register device in tenant | ✅ Implemented |
| `/platform/devices/<device_id>/reassign/` | POST | Platform Admin (session) | Reassign device to different tenant | ✅ Implemented |

### Push & Identity

| Endpoint | Method | Auth | Function | Status |
|---|---|---|---|---|
| `/me/` | GET | Authenticated (session) | Current user info | ✅ Implemented |
| `/tenants/` | GET | Authenticated (session) | User's tenant memberships | ✅ Implemented |
| `/tenant/modules/` | GET | Authenticated (session) | Tenant module entitlements | ✅ Implemented |
| `/devices/push-token/` | POST/DELETE | Authenticated (session) | Register/revoke push endpoint | ✅ Implemented |

### Platform Admin Tenant & Module Management

| Endpoint | Method | Auth | Function | Status |
|---|---|---|---|---|
| `/platform/tenants/` | GET | Platform Admin (session) | List all tenants | ✅ Implemented |
| `/platform/tenants/<tenant_id>/approve/` | POST | Platform Admin (session) | Approve tenant | ✅ Implemented |
| `/platform/tenants/<tenant_id>/modules/<module_key>/` | PUT | Platform Admin (session) | Update tenant module entitlement | ✅ Implemented |
| `/platform/modules/` | GET | Platform Admin (session) | List platform modules | ✅ Implemented |
| `/platform/modules/<module_key>/install/` | POST | Platform Admin (session) | Install platform module | ✅ Implemented |

## Smoke Test Results

**Command:**
```bash
python infrastructure/a3-lab/smoke_test.py \
    --api-base-url https://supa-api.home.arpa:8443 \
    --ca-file /tmp/caddy-local-root.crt
```

**Results (2026-12-09):**

The rewritten smoke test only asserts *reachability* and *rejection*. It never
labels an enrollment *submission* as PASS.

| Check | Category | Status | Detail |
|---|---|---|---|
| DNS Resolution | reachability | PASS | `supa-api.home.arpa` → `192.168.1.8` |
| TCP Connectivity | reachability | PASS | Connected to `supa-api.home.arpa:8443` |
| TLS Certificate | tls | PASS | Valid for `supa-api.home.arpa`, Issuer: Caddy Local Authority - ECC Intermediate, SAN: DNS:supa-api.home.arpa |
| API Root Reachable | reachability | PASS | HTTP 200, Via: 1.1 Caddy |
| Protected Endpoint Rejects Anonymous | auth_rejection | PASS | HTTP 401 for `/api/v1/me/` |
| Enrollment Rejects Malformed Token | invalid_token_rejection | PASS | HTTP 403 for a `supa1.invalid` token — **NOT** proof of enrollment success |
| Valid Enrollment Submission | not_run | NOT RUN | Requires Platform Admin session; proven by backend integration tests |
| Certificate-Chain Retrieval | not_run | NOT RUN | Requires an issued intent; proven by backend integration tests |

**Summary:** 6 passed, 0 failed, 2 not run.

> **Correction from the previous revision:** the earlier report labelled a
> malformed-token rejection as an "Enrollment Token Required / PASS" check and
> presented it alongside a 7/7 summary as if enrollment worked. A malformed-token
> rejection only proves the endpoint refuses bad input. Positive-path enrollment
> and certificate-chain retrieval are now proven separately by
> `backend/platform_core/tests/test_enrollment_positive_path.py`, not by this
> transport smoke test.

## Backend vs Firmware Contract Verification

### CSR Submission (`/device-enrollment/submissions/`)

| Aspect | Backend | Firmware (`send_a3_live_session.py`) | Match |
|---|---|---|---|
| URL | `/api/v1/device-enrollment/submissions/` | `{api_base_url}/api/v1/device-enrollment/submissions/` | ✅ |
| Method | POST | POST | ✅ |
| Auth | None (token in JSON body) | `enrollment_token` in body | ✅ |
| Request Body | `{enrollment_token, csr_pem}` | Same | ✅ |
| Required Header | `Idempotency-Key` | `Idempotency-Key: a3-<sha256(csr)>` | ✅ |
| Optional Header | `X-Correlation-ID` | `X-Correlation-ID: <uuid>` | ✅ |
| Response | 202 `{intent_id, status, csr_sha256}` | Parsed for `intent_id`, validates `csr_sha256` | ✅ |
| Error Handling | 400/403/404/409/425/429/500/502/503/504 | `IssuanceError` raised for non-2xx | ✅ |

### Certificate Chain Retrieval (`/device-enrollment/submissions/<intent_id>/certificate-chain/`)

| Aspect | Backend | Firmware | Match |
|---|---|---|---|
| URL | `/api/v1/device-enrollment/submissions/<intent_id>/certificate-chain/` | Same pattern | ✅ |
| Method | POST | POST | ✅ |
| Auth | None (token in JSON body) | `enrollment_token` in body | ✅ |
| Request Body | `{enrollment_token}` | Same | ✅ |
| Response | 200 `{intent_id, device_id, certificate_pem, chain_pem[], certificate_fingerprint}` | Parsed and validated | ✅ |
| Validation | Issued chain bounded to 1-5 (Registry model) | Validates `intent_id`, `device_id`, fingerprint matches leaf, chain length 1-3 (root + up to 2 intermediates), ASCII PEM | ✅ for the single-root POC; bound differs (see note) |
| Polling | N/A | `poll_device_certificate_chain` with 120s timeout, 2s interval | ✅ |

> **Chain-length bound note:** the backend/Registry accept up to 5 chain
> certificates, while the A3 firmware frames + host helper accept at most 3
> (root + up to 2 intermediates). The isolated step-ca POC signs directly from
> the root, so `chain_pem` has length 1 and the contracts match. A future CA with
> a deeper hierarchy must be constrained to ≤3 certificates for the A3 profile,
> or the firmware limit must be raised by a separate, reviewed protocol change.
> This was **not** changed here.

### CSR Profile (Backend `validate_device_csr` vs Firmware)

| Constraint | Backend | Firmware (generated by device) | Match |
|---|---|---|---|
| Max size | 16 KiB | ESP32 generates within bounds | ✅ |
| PEM format | Exactly one CSR | Single CSR emitted | ✅ |
| Signature | ECDSA-SHA256 | P-256 key, ECDSA-SHA256 | ✅ |
| Key type | EC P-256 (secp256r1) | ESP32 hardware RNG, P-256 | ✅ |
| CN | Must equal device UUID | Device UUID from Registry | ✅ |
| Subject | Only CN | Single CN attribute | ✅ |
| Extensions | Exactly one SAN | Single SAN with URI | ✅ |
| SAN value | `urn:supa:device:<device_id>` | Same | ✅ |

### Certificate Profile (Backend `validate_issued_certificate_profile`)

| Constraint | Backend | Expected from step-ca | Match |
|---|---|---|---|
| CN | Must equal device UUID | Template enforces | ✅ |
| SAN | Exactly `urn:supa:device:<device_id>` | Template enforces | ✅ |
| BasicConstraints | CA=false | Template enforces | ✅ |
| KeyUsage | digitalSignature only | Template enforces | ✅ |
| ExtendedKeyUsage | clientAuth only | Template enforces | ✅ |
| Key type | EC P-256 | step-ca issues P-256 | ✅ |
| Signature | ECDSA-SHA256 | step-ca uses SHA256 | ✅ |
| Validity | >0, ≤90 days | step-ca configured 23h | ✅ |
| Public key match | Must match CSR | Verified by backend | ✅ |

### A3 Protocol Frames (Firmware → ESP32)

The firmware sends these frames over USB-UART after retrieving the certificate chain:

| Frame | Content | Backend Source |
|---|---|---|
| `CERT\|LEAF\|<b64>` | Device leaf certificate (DER, base64) | `certificate_pem` from chain endpoint |
| `CERT\|CHAIN\|<b64>` | Intermediate CA(s) (0-2) | `chain_pem[:-1]` |
| `CERT\|ROOT\|<b64>` | Root CA | `chain_pem[-1]` |
| `CERT\|BROKER\|<b64>` | Broker CA certificate | `--broker-ca` argument |
| `BROKER\|<host>\|<port>\|<server_name>` | MQTT broker connection info | `--broker-host`, `--broker-port`, `--broker-server-name` |
| `TOPICS\|<tenant_id>\|<peer_device_id>\|<other_tenant_id>` | MQTT topic authorization | `--tenant-id`, `--peer-device-id`, `--other-tenant-id` |
| `COMMIT\|<sha256>` | Digest of all cert DERs | Computed by `build_a3_material_frames` |

**Verification:** The ESP32 firmware `lab_a3_protocol.c` validates frame order, bounds, duplicates, and the final COMMIT digest. This matches the backend's issued chain structure.

## Security Findings

1. **TLS Verification Enforced:** All HTTPS requests use `ssl.CERT_REQUIRED` and `check_hostname=True`. No `verify=False` or `curl -k` in test code.

2. **No Secrets in Source/Logs:** Enrollment tokens read from TTY with echo disabled (`read_hidden_enrollment_token`). Tokens never written to disk or logged.

3. **Token Scoping:** Enrollment tokens embed `tenant_id` and `authorization_id`; tampering detected via HMAC. Tokens bound to single authorization; cannot be reused across intents.

4. **Tenant Isolation:** All device endpoints enforce tenant context via `tenant_database_scope` middleware and RLS policies. Cross-tenant access returns 404.

5. **Idempotency:** All mutating endpoints require `Idempotency-Key` header. Duplicate submissions with same key return cached response.

6. **CSRF Protection:** Session-authenticated endpoints use Django's CSRF middleware. Token-scoped enrollment endpoints are stateless (no CSRF needed).

7. **Certificate Chain Validation:** Firmware validates chain against pinned step-ca root (`--root` argument), not the Caddy API CA.

8. **Private Key Never Leaves Device:** ESP32 generates key in RAM; only CSR (public) transmitted. Private key zeroized at session end.

## Known Limitations

| Limitation | Impact | Mitigation |
|---|---|---|
| Smoke test uses `/etc/hosts` for DNS | Requires manual setup; not automated | Documented in runbook; CI would need proper DNS |
| No physical ESP32 testing | A3 live session not run on hardware | Marked NOT RUN — HARDWARE REQUIRED |
| step-ca is disposable POC | Not production PKI | Explicitly labeled; ADR-019 Proposed |
| Caddy CA is local/internal | Not publicly trusted | Lab-only; documented |
| No MQTT broker integration test | Broker ACL rendering tested in isolation | `test_registry_mqtt_acl_*` unit tests pass |
| Android provisioning not implemented | A4 gate not met | Separate milestone |

## Test Commands Executed

```bash
# Ruff lint (whole backend, including new test modules)
.venv/bin/ruff check backend/
# Result: All checks passed

# Full backend suite CI runs (platform_core + webapp)
.venv/bin/pytest -c backend/pytest.ini backend/platform_core/tests backend/webapp/test_webapp.py -q
# Result: 116 passed

# Positive-path enrollment integration tests (real adapter + synthetic in-process CA)
.venv/bin/pytest backend/platform_core/tests/test_enrollment_positive_path.py -v
# Result: 8 passed

# Negative-path enrollment security tests
.venv/bin/pytest backend/platform_core/tests/test_enrollment_negative_path.py -v
# Result: 12 passed

# Firmware host tests
.venv/bin/pytest firmware/m5_2_1_phase_a/tools/ -q
# Result: 103 passed, 1 skipped, 42 subtests passed

# PostgreSQL RLS integration (disposable container, isolated from the lab DB)
.venv/bin/python backend/scripts/check_postgres_rls.py
# Result: PostgreSQL RLS integration checks passed.

# HTTPS reachability & rejection smoke test (against the running lab)
python infrastructure/a3-lab/smoke_test.py \
    --api-base-url https://supa-api.home.arpa:8443 \
    --ca-file /tmp/caddy-local-root.crt
# Result: 6 passed, 0 failed, 2 not run
```

## Files Created/Modified

| File | Description |
|---|---|
| `infrastructure/a3-lab/smoke_test.py` | Rewritten: reachability + rejection only; positive path explicitly NOT RUN |
| `backend/platform_core/tests/test_enrollment_positive_path.py` | Positive-path E2E via real step-ca adapter + synthetic in-process CA (new) |
| `backend/platform_core/tests/test_enrollment_negative_path.py` | Negative-path token/CSR/tenant/idempotency security tests (new) |
| `docs/milestones/m5-2-1-a3-https-api-validation.md` | Corrected status, categories, and commit reference (this document) |
| `docs/milestones/m5-2-1-a3-positive-path-preflight.md` | Positive-path preflight report (new) |
| `.github/workflows/ci.yml` | Compile-check the smoke test in the infrastructure job |

## Next Steps Requiring User Intervention

| Step | Description | Status |
|---|---|---|
| 1. Add `/etc/hosts` entry | `192.168.1.8 supa-api.home.arpa` | ⚠️ BLOCKED — manual `sudo` edit required |
| 2. Create Platform Admin | `bash infrastructure/a3-lab/create-platform-admin.sh` | ⚠️ BLOCKED — needs platform admin credentials |
| 3. Authorize device for A3 | `python infrastructure/a3-lab/authorize-device.py --tenant-id $TENANT --device-id $DEVICE` | ⚠️ BLOCKED — needs Platform Admin, tenant, device |
| 4. Run A3 live session | `python firmware/m5_2_1_phase_a/tools/send_a3_live_session.py ...` | 🔴 NOT RUN — HARDWARE REQUIRED |
| 5. Process issuance intent | `bash infrastructure/a3-lab/process-intent.sh $TENANT $INTENT` | 🔴 NOT RUN — HARDWARE REQUIRED |

## Test Status Summary

| Category | Tests | Result |
|---|---|---|
| Backend unit + integration suite | 116 | ✅ PASS |
| Positive-path enrollment (real adapter + synthetic CA) | 8 | ✅ PASS |
| Negative-path enrollment security | 12 | ✅ PASS |
| Ruff lint | - | ✅ PASS |
| PostgreSQL RLS integration | - | ✅ PASS |
| Firmware host tests | 103 (+1 skipped) | ✅ PASS |
| HTTPS reachability & rejection smoke | 6 | ✅ PASS (2 NOT RUN by design) |
| Physical ESP32 A3 session | - | 🔴 NOT RUN — HARDWARE REQUIRED |
| Physical ESP32 MQTT mTLS | - | 🔴 NOT RUN — HARDWARE REQUIRED |
| Android BLE Security 2 | - | 🔴 NOT RUN — HARDWARE REQUIRED |

## Commit Reference

- Baseline for this work: `c79d8e8`
- Follow-up commit: see the commit that adds the positive/negative-path tests,
  the corrected smoke test, and this documentation on branch
  `feat/m5.2.1-phase-a-esp32-poc`.

PR #13 remains open and unmerged per project policy.