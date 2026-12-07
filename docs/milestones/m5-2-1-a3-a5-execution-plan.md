# M5.2.1-A3 through A5 — Execution Plan and Acceptance Gates

**Status (2026-12-08):** Product Owner approved this decomposition. This document records the execution sequence and evidence boundaries; it does not claim A3, A4, or A5 implementation/physical acceptance is complete. PR #13 remains open, Draft, and unmerged.

## Scope and order

1. **A3 — Isolated CA and device-to-Mosquitto mTLS vertical slice**
2. **A4 — Physical BLE ESP-IDF Unified Provisioning Security 2 and unique PoP validation**
3. **A5 — End-to-end integration verification, negative security tests, evidence reconciliation, and final Phase A review**

A3 and A4 may have software work performed in parallel, but A5 is an exit review and cannot pass until the required A3/A4 evidence exists.

## A3 — Isolated CA and device-to-Mosquitto mTLS vertical slice

### Scope

- Use only a disposable, isolated test CA environment. \`step-ca\` remains a POC candidate; this does not select a production CA or accept ADR-019.
- Reuse the CSR generated on the ESP32. The CSR is public material; the private key must remain on the ESP32 and must never be exported.
- Issue a short-lived test certificate with the agreed device profile: CN = immutable Device Registry UUID; exactly one URI SAN \`urn:supa:device:{device_id}\`; ECDSA P-256; ECDSA-SHA256; non-CA; clientAuth-only EKU; digitalSignature-only KeyUsage; bounded test validity.
- Validate the complete chain against an explicit test trust anchor, certificate validity, identity, CSR public-key match, EKU, KeyUsage, and lifetime before installing the certificate.
- Install only the leaf certificate and required public chain on the device. Never transfer the private key.
- Connect the device to an isolated Mosquitto mTLS listener. Broker identity must derive from the client certificate, not a payload or MQTT username supplied by the device.
- Bind the certificate identity to the existing Device Registry identity and a valid active assignment before granting topic ACLs. Deny unknown, suspended, revoked, retired, released, reassigned, expired, or mismatched identities.
- Demonstrate allowed publish/subscribe topics and denied cross-device/cross-tenant topics.
- Keep CA private keys, enrollment PoP, bearer tokens, production credentials, and production trust anchors out of Git and logs.

### Exit criteria

- A certificate is issued for the actual ESP32-generated CSR, not merely a host-generated synthetic CSR.
- Independent verification proves that the certificate public key matches the CSR and that the complete chain/profile is valid.
- The certificate is installed without exporting the device private key.
- The ESP32 establishes mTLS to the isolated broker using its own certificate.
- Registry identity and active assignment determine authorization; positive and negative ACL cases pass.
- Test CA/broker state and artifacts are disposable, isolated, and documented.

### Evidence already available (not A3 acceptance)

- A separate disposable step-ca experiment issued a certificate for a host-generated synthetic CSR only.
- M5.2.0 has an independent Mosquitto mTLS/ACL/CRL POC using its own temporary CA.
- The device-generated CSR was physically captured and its CSR profile/self-signature were verified, but it has not been issued or installed.

### Blocking inputs and safety boundaries

- The actual public CSR file currently exists only on the user's workstation and is not present in this repository or the current execution environment. It must be supplied to the isolated issuance workflow; do not regenerate a different identity and describe it as the previously captured device CSR.
- The existing firmware path currently reaches CSR-ready and has no implemented certificate-install or MQTT mTLS path. A3 requires implementation and fresh CI/build validation.
- Any further board reset, flash, erase, serial write, or firmware installation requires separate scope-specific authorization. The earlier Lab-safe reprovisioning authorization is not blanket authorization for A3.
- No production CA, production tenant, production broker, or production secret may be used.

## A4 — Physical BLE Security 2 and unique PoP validation

### Scope

- Validate the production-security BLE provisioning implementation with ESP-IDF Unified Provisioning Security 2 (SRP6a + AES-256-GCM).
- Generate a unique PoP for the test device, bind its verifier to that device, and keep the PoP in a controlled secret channel/QR label. Do not reuse PoP across devices.
- Verify successful provisioning with the correct PoP and rejection with an incorrect PoP.
- Verify that captured provisioning traffic does not expose Wi-Fi credentials in plaintext.
- Verify that the device identity and CSR are stable for the same enrollment attempt and that replay/invalid inputs fail closed.
- Record exact firmware profile, ESP-IDF/component versions, client application/version, device identity, test setup, and sanitized logs.

### Exit criteria

- A physical BLE client successfully discovers and provisions the ESP32 using the correct per-device PoP.
- An incorrect PoP is rejected.
- Wi-Fi credentials are not exposed in plaintext over the BLE provisioning exchange.
- No PoP or Wi-Fi password appears in logs, repository, CI artifacts, or command-line arguments.
- Evidence is reproducible and reviewed.

### Blocking inputs and safety boundaries

- The development laptop has no Bluetooth adapter. A compatible external BLE host (for example, an authorized Android phone with a reviewed provisioning client) is required; USB-UART Lab-safe testing is not a substitute for BLE Security 2.
- The recorded board eFuse state has Flash Encryption and Secure Boot inactive. The current production-security profile requires Flash Encryption already enabled and must not be flashed around this guard.
- Do not weaken profile guards, burn eFuses, activate Flash Encryption/Secure Boot, or flash/reset the board without a separate explicit hardware authorization and a reviewed recovery/backup procedure.
- The previously noted potential PoP logging issue in Espressif Android lib-2.4.4 must be resolved or a reviewed alternative client must be used before treating an Android client as trusted test tooling.

## A5 — End-to-end integration and Phase A acceptance review

### Scope

- Run the A3 issuance/install/mTLS/Registry/ACL path and A4 BLE/PoP path as one traceable test scenario.
- Add/execute negative tests for invalid chain, wrong device identity, mismatched public key, expired certificate, wrong EKU/KeyUsage, wrong PoP, replayed enrollment, inactive assignment, suspended/revoked/retired device, and cross-tenant topic access.
- Verify audit/correlation evidence without leaking bearer tokens, PoP, private keys, Wi-Fi credentials, or CA secrets.
- Verify that device private key material never enters host capture files, Git, API payloads, logs, or CI artifacts.
- Reconcile all milestone reports and PR #13 description with exact test evidence and remaining limitations.
- Perform an independent technical review and record a pass/partial/fail decision for each acceptance criterion.

### Exit criteria

- Every A3 and A4 acceptance criterion has reproducible evidence.
- All required CI jobs pass on the final branch head.
- Negative security tests fail closed.
- Documentation distinguishes synthetic/software tests from physical device evidence.
- No unresolved critical/high security finding remains in the Phase A scope.
- Phase A is accepted only if all mandatory physical and software gates pass; otherwise report partial completion and list exact blockers.

### Explicit exclusions

- Production CA/Root CA/Intermediate CA deployment or selection.
- Production trust-anchor custody, HSM/PKCS#11 integration, production signing keys, or production enrollment.
- eFuse changes, Flash Encryption/Secure Boot activation, or production firmware rollout without separate approval.
- M5.2.3 revocation propagation, broker cache invalidation, active MQTT session termination, and proof of the 60-second revocation target. A5 may record integration observations but must not claim this separate milestone complete.
- Any claim that post-provisioning NVS/PHY contents are clean; those readbacks remain unknown after the prior no-reset inspection stopped.

## Current gate snapshot

| Gate | Current evidence | Status |
|---|---|---|
| Device-generated CSR | Physical CSR captured; public key/profile/self-signature validated | Passed |
| Isolated CA issuance for device CSR | Only host-generated synthetic CSR issuance experiment exists | Open |
| Certificate install on ESP32 | No installation evidence or implementation path yet | Open |
| ESP32-to-Mosquitto mTLS | Independent broker POC exists; device mTLS not tested | Open |
| BLE Security 2 correct-PoP physical test | Not performed | Open |
| BLE Security 2 wrong-PoP rejection | Not performed | Open |
| A3/A4 end-to-end negative tests | Not performed | Open |
| Post-provisioning NVS/PHY | No-reset inspection incomplete; contents unknown | Unknown / not an A3-A5 pass criterion |
| Revocation propagation <= 60 seconds | Not demonstrated; separate M5.2.3 gate | Deferred |
