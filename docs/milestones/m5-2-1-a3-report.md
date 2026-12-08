# M5.2.1-A3 — Isolated CA, live certificate session, and broker mTLS report

**Status (2026-12-08):** Software implementation for A3.1a–A3.1e is complete on branch `feat/m5.2.1-phase-a-esp32-poc`. Physical ESP32 evidence (issuance of a live device-generated CSR, on-device install, and device mTLS) was **not** obtained: no board reset, flash, serial provisioning write, eFuse change, Flash Encryption, or Secure Boot operation was performed. A3 is therefore **not accepted**, A5 is **not complete**, and PR #13 remains OPEN, Draft, and unmerged.

## Evidence boundaries

| Category | What it proves | What it does **not** prove |
|---|---|---|
| Backend unit/integration tests with a fake CA | Adapter/worker contract, idempotency, ambiguity handling, lifecycle revalidation, RLS, token-scoped retrieval, ACL/binding rendering | Interoperability with a real CA or a real device |
| Isolated step-ca POC (`exercise_adapter.py`) | The adapter issues, replays idempotently, and passively revokes through the real step-ca `/sign` and `/revoke` APIs for a **host-generated synthetic** P-256 CSR | That an ESP32-generated CSR was issued, installed, or used |
| Mosquitto POC (`infrastructure/mqtt/poc`) | mTLS, CRL rejection, certificate-fingerprint-to-Registry binding, topic ACLs, and SIGHUP revocation with **host-generated fixture** certificates | ESP32 TLS interoperability or production Registry synchronization |
| ESP-IDF Docker build | `lab-safe` and `production-security` profiles compile; sizes/margins pass | Runtime behavior on a board |
| Firmware host tests (99) | Bounded frame state machine, certificate profile validation, host helper HTTP/serial logic | Physical USB-UART or mTLS execution |

## Delivered work (A3.1a–A3.1e)

### A3.1a — Bounded serial state machine and host protocol

- `firmware/m5_2_1_phase_a/main/lab_a3_protocol.h` / `.c`: pure, ESP-IDF-free state machine for the ordered A3 certificate frames, duplicate/order/bounds rejection, and terminal `COMMIT` handling.
- `firmware/m5_2_1_phase_a/tools/test_a3_protocol.py`: frame ordering, duplicate, truncation, bounds, non-ASCII, digest, and post-commit rejection tests.
- `firmware/m5_2_1_phase_a/tools/send_a3_live_session.py`: separate A3 host helper. It reads the CSR, submits once through the A2 API, polls the durable intent, builds only public base64-DER frame material, and decodes device status lines. It never accepts or writes a private key.
- `firmware/m5_2_1_phase_a/tools/test_send_a3_live_session.py`: helper tests for framing, token handling, hidden token input, HTTP errors, polling, and no-retry behavior.
- The A1 helper `send_lab_wifi.py` was left semantically unchanged.

The transport contract is documented in [A3.1 live certificate session](m5-2-1-a3.1-live-certificate-session.md#implemented-frame-contract-software-2026-12-08): base64-DER slots `CERT|LEAF`, `CERT|CHAIN` (0–2 intermediates), `CERT|ROOT`, `CERT|BROKER`, then `BROKER|`, `TOPICS|`, and a terminal `COMMIT|<sha256>` over concatenated DER bytes.

### A3.1b — Concrete isolated-CA adapter, journal, and worker

- `backend/platform_core/devices/step_ca.py`: `StepCaConfig`, `StepCaJournal`, `StepCaIssuer`, and `StepCaTrustVerifier`.
  - CSR-bound one-use token via `step ca token <cn> --san urn:supa:device:<uuid>`; CSR submitted to `/sign`.
  - Issuance/revocation journal uses stable request references; unknown outcomes remain `UNKNOWN` and are never blindly resubmitted.
  - Passive revocation uses `step ca token <serial> --revoke` and `/revoke`.
  - Trust verifier requires the pinned root as the last chain element and validates signatures.
- `backend/platform_core/management/commands/process_device_issuance.py`: operator-run worker for one tenant/intent using environment configuration.
- Migration `0009_deviceissuanceintent_issued_certificate_pem_and_more.py` stores only validated public leaf/chain PEM on the intent.
- Token-scoped retrieval: `POST device-enrollment/submissions/<intent_id>/certificate-chain/` accepts the enrollment token and returns public material only after Registry binding and active eligibility. The token must hash-match the authorization that created the intent; cross-tenant and mismatched-token access is denied.
- `backend/platform_core/tests/test_step_ca.py`: adapter config, CSR binding, idempotent replay, ambiguous/unknown handling, revocation reconciliation, wrong-device-profile rejection.
- `backend/platform_core/tests/test_device_enrollment.py`: issuance/chain retrieval, lifecycle, tenant isolation, and token-mismatch negative cases.

### A3.1c — On-device validation and in-RAM installation

- `firmware/m5_2_1_phase_a/main/app_main_lab_safe.c`: A3 certificate phase decodes bounded base64-DER, computes/validates the commit digest, verifies the leaf/intermediate chain to the pinned root, enforces CN/URI-SAN identity, non-CA, P-256, SHA-256, digitalSignature-only KeyUsage, clientAuth-only EKU, and validity, then performs an mbedTLS key-pair check against the still-live CSR key before installing the certificate in RAM.
- `firmware/m5_2_1_phase_a/tools/validate_lab_certificate.py`: host-side ordered chain/profile validation with the same identity/profile rules, backward-compatible `--intermediate/--root`, and tests.

### A3.1d — ESP32 MQTT mTLS client and Registry-backed broker authorization

- Minimal MQTT 5 mTLS client in `app_main_lab_safe.c` using the pinned broker CA and the device leaf/key; exercises own publish/subscribe plus cross-device and cross-tenant denials, then tears down.
- `infrastructure/mqtt/poc/plugin/registry_cert_binding.c` + `Dockerfile`: test-only Mosquitto auth plugin built against exact 2.1.4 headers (pinned tarball SHA-256). It computes the SHA-256 fingerprint of the TLS client certificate, looks it up in the Registry binding map, and replaces the MQTT username with the bound device UUID. Same-CN/different-fingerprint certificates are rejected.
- `backend/platform_core/devices/mqtt_acl.py`: `_eligible_device_credentials` plus `render_mqtt_device_certificate_bindings`; both require an active assignment, active device/tenant, and an active non-expired credential, and reject malformed fingerprints.
- `infrastructure/mqtt/poc/render_registry_acl.py` and `run.sh`: render both ACLs and the fingerprint map, install them before broker start, and reload both on SIGHUP.
- `backend/platform_core/tests/test_devices.py`: binding-map positive, expired, revoked, cross-tenant, and MQTT ACL tests.

### A3.1e — CI, docs, and review

- `.github/workflows/ci.yml`:
  - firmware host-test list now includes `test_a3_protocol.py` and `test_send_a3_live_session.py`;
  - new `step-ca-poc` job downloads a pinned step CLI (SHA-256 verified), starts the isolated CA, and runs the adapter exercise;
  - the existing `mqtt-security-poc` job now builds the pinned plugin and runs the binding/revocation assertions.
- `infrastructure/pki/step-ca/poc/`: disposable step-ca Compose deployment, template, setup/health script, adapter exercise, and README.
- `infrastructure/mqtt/poc/README.md`: updated for the certificate-binding plugin, bindings map, and scope limits.
- `docs/milestones/m5-2-1-a3.1-live-certificate-session.md`: frame contract and evidence updates.

## Verification actually executed (2026-12-08)

All local checks were run in this workspace and CI was read back from GitHub Actions; results below are observed, not assumed.

| Check | Command | Result |
|---|---|---|
| Python lint | `ruff check backend` | `All checks passed!` |
| Django checks | `DJANGO_DB_NAME=/tmp/... python backend/manage.py check` | `System check identified no issues (0 silenced).` |
| Migration drift | `DJANGO_DB_NAME=/tmp/... python backend/manage.py makemigrations --check --dry-run` | `No changes detected` |
| Backend suite | `pytest -c backend/pytest.ini backend/platform_core/tests backend/webapp/test_webapp.py -q` | `93 passed in 64.43s` |
| Firmware host tests | `python -m unittest <11 test modules>` in `tools/` | `Ran 99 tests`, `OK (skipped=1)` |
| Firmware build (lab-safe) | Docker `espressif/idf:v5.5.2`, `build_profile.py --profile lab-safe` | built; app `0xca380`, bootloader headroom `0x940` |
| Firmware build (production-security) | Docker `espressif/idf:v5.5.2`, `build_profile.py --profile production-security` | built; app `0xfcb50`, bootloader headroom `0x110` |
| Mosquitto POC | `bash infrastructure/mqtt/poc/run.sh` | `M5.2.0 MQTT POC passed: 15 checks` |
| step-ca POC (setup) | `bash infrastructure/pki/step-ca/poc/setup.sh --reset` | `Isolated step-ca is healthy on https://localhost:19443` |
| step-ca POC (adapter) | `exercise_adapter.py --step-cli .../step` | issued serial/chain, `idempotent replay returned the same certificate`, `revoke=confirmed`, `reconcile_revocation=confirmed` |
| PostgreSQL RLS script (local, PostgreSQL 17) | `manage.py migrate` then `scripts/check_postgres_rls.py` with a local `postgres:17` container | `PostgreSQL RLS integration checks passed.` |
| GitHub Actions (implementation head `7516045`) | push run `48065929362` and PR run `48065938922` | both runs: **8/8 jobs success** (backend, RLS, infrastructure, Mosquitto, step-ca, both ESP-IDF profiles, Android) |

### Mosquitto POC assertions (observed)

1. No client certificate rejected.
2. Untrusted CA rejected.
3. Expired certificate rejected.
4. Same-CN certificate with an unregistered fingerprint rejected.
5. Registered fingerprint binds the Registry device and own-topic publish succeeds.
6. Second device publishes to its own topic.
7. Backend publisher cannot publish telemetry outside command/configuration.
8. Cross-device/cross-tenant publish not delivered.
9. Own command-topic subscriptions accepted for both devices.
10. Cross-device subscription denied.
11. CA-revoked certificate rejected on a new connection.
12. SIGHUP revokes an already-established subscription without restart.
13. Registry-revoked fingerprint cannot open a new connection after binding reload.

### step-ca POC observation (host synthetic CSR only)

```
issued serial=182989624833135237531770412610115976647 chain=2
profile valid: subject=CN=aa61fa9e-c538-4e00-90fa-0c24e8b28c13 lifetime=23:01:00
idempotent replay returned the same certificate
revoke=confirmed
reconcile_revocation=confirmed
```

The 23-hour request keeps the complete lifetime inside the 24-hour device-profile ceiling because step-ca backdates `notBefore` by one minute.

## Security and contract properties preserved

- Durable issuance intent with a stable issuer request reference; ambiguous post-submit outcomes remain `UNKNOWN` and are reconciled, never blindly retried.
- External CA calls occur outside the intent claim transaction; the verified result is stored in a separate transaction after revalidation.
- Lifecycle/active-assignment revalidation happens at claim, retrieval, and bound-credential checks.
- The device private key is generated and retained only in ESP32 RAM; no host helper, API payload, log, migration, or fixture contains it.
- The public certificate chain is returned only to a token holder whose token hash matches the creating authorization, and only while the tenant/device/assignment/credential remain eligible.
- Broker authorization does not trust a device-supplied MQTT username: the plugin derives identity from the TLS certificate fingerprint and the Registry binding, then ACL evaluation uses that identity.
- Malformed fingerprints are skipped rather than authorizing a connection; a failed binding reload fails closed by installing an empty map.
- No production CA, tenant, broker, trust anchor, token, or secret was used.

## Open items and remaining hardware actions

1. **Physical A3 evidence (requires separate authorization):** flash/run the A3 `lab-safe` firmware, connect the board over USB-UART, generate a fresh on-device CSR, run `send_a3_live_session.py` against the isolated Ca/broker, and capture sanitized evidence of issuance, on-device validation, in-RAM install, and ESP32 mTLS positive/negative topic tests. None of this was performed.
2. **CI:** the workflow and the new `step-ca-poc` job were observed green on implementation head `7516045584582c0803925264ebb21493d9c96327` (8/8 jobs on both the push and pull-request runs). The first run exposed a PostgreSQL not-null violation in the raw RLS fixture, fixed in that head; the final docs-only commit is a documentation change.
3. **Production gaps (out of A3 scope):** production CA selection/custody, reviewed production broker auth plugin, atomic/monitored Registry-to-Mosquitto publisher, production revocation propagation, and high availability remain open.
4. **A4/A5:** unchanged and not started/accepted here. Physical BLE Security 2 and the A5 end-to-end review remain blocked on hardware authorization and the A3 physical evidence above.

## Commit references

- Implementation commit: `6fd8af52f42dfbaac17a886368781bf2b3f9226c` (`feat: implement A3 live certificate session and isolated CA/broker POC`).
- RLS fixture fix / CI-green head: `7516045584582c0803925264ebb21493d9c96327` (`fix: seed new issuance-intent columns in the RLS fixture`).
- Branch: `feat/m5.2.1-phase-a-esp32-poc`; PR #13 remains Draft and unmerged.
