# M5.2.1-A3 — CSR Intake and Device-Key Continuity Preflight

**Status (2026-12-08):** CSR intake/profile verification passed. A3 certificate issuance, device installation, and ESP32-to-Mosquitto mTLS are not yet accepted. This is a preflight evidence record, not an A3 completion report.

## Supplied artifact

The Product Owner supplied `supa-m521-lab-device.csr` in the current ChatGPT conversation. The file was read from the uploaded artifact path and inspected locally; its PEM body and public key are not copied into this repository.

- Encoding: PEM PKCS#10 certificate signing request
- File size: 505 bytes
- OpenSSL CSR self-signature verification: passed
- Subject CN: `35a9291d-b405-40f7-b23d-0204fb0b0940`
- Public-key algorithm/curve: ECDSA / P-256 (`prime256v1`)
- CSR signature: ECDSA-SHA256
- Subject Alternative Name: exactly one URI, `urn:supa:device:35a9291d-b405-40f7-b23d-0204fb0b0940`
- SHA-256 of DER-encoded CSR: `1da2af6cadf98224c976b30795db52b5edbd10b9783ae0e2d2a6af4398c16401`

The CSR contains public material only. No private key was uploaded, requested, or inspected. The requested certificate EKU and KeyUsage are certificate-issuance profile constraints; their absence from the CSR does not establish that the issued certificate will meet them.

## Critical device-key continuity finding

The existing Lab-safe firmware creates the private key in RAM. Its A1 `END|<CSR-DER-SHA256>` path calls `cleanup_session_resources()`, which calls `clear_application_secrets()`; that function frees and zeroizes the application-owned `s_device_key`, clears the CSR buffers, and then the firmware restarts.

Consequently, the uploaded CSR proves that the device generated a valid public-key request during the earlier session, but it does **not** prove that the device still possesses the corresponding private key. The current Lab-safe firmware has no certificate-install or MQTT mTLS path, and it does not persist this private key. Issuing a certificate for this old CSR would therefore not produce a usable device credential for a later mTLS session on the current firmware.

Do not install, copy, or export any private key to the host as a workaround. Do not describe a certificate issued for this CSR as device-mTLS evidence unless a fresh device proof-of-possession test demonstrates use of the matching private key.

## Required A3 implementation adjustment

The A3 firmware/software vertical slice must preserve the private key only in device RAM across the bounded issuance/install/connect sequence:

1. Device generates a fresh P-256 key and CSR.
2. Host captures only the public CSR and submits it to the isolated test CA.
3. Host returns the issued leaf certificate and public chain to the same live device session.
4. Device verifies the leaf certificate's public key matches its in-RAM private key, and validates identity/profile/validity against a pinned test trust anchor.
5. Device connects to the isolated Mosquitto listener using the in-RAM private key and installed public certificate chain.
6. Device runs positive and negative topic authorization checks, then performs bounded cleanup and restarts.

This is a disposable, single-boot lab demonstration only. It does not establish persistent credential storage, production key protection, or readiness for power-cycle/reconnect. Keep the session deadline bounded and fail closed on timeout, malformed certificate, key mismatch, trust/profile failure, or broker authorization failure. The host must never receive the private key.

The existing uploaded CSR may be retained as a profile-validation fixture, but should not be used for the device-mTLS run. A fresh CSR must be generated after the revised firmware path is installed and kept within the live device session until the certificate is returned and the mTLS test completes.

## Current A3/A4/A5 gates

| Gate | Evidence | Status |
|---|---|---|
| Uploaded CSR profile and self-signature | OpenSSL verification and profile inspection above | Passed |
| Device still holds private key for uploaded CSR | A1 cleanup frees key and restarts firmware | Not established; do not assume |
| Isolated CA issuance for a fresh live-session device CSR | Not performed | Open |
| Certificate profile/chain verification and device key match | No issued certificate | Open |
| Certificate install on ESP32 | No install path in current Lab-safe firmware | Open |
| ESP32-to-Mosquitto mTLS and Registry-backed ACL | No device mTLS path/test | Open |
| Physical BLE Security 2 correct/wrong PoP | Laptop has no Bluetooth; no compatible BLE host/client evidence supplied | Open |
| A5 negative/end-to-end review | Depends on A3 and A4 evidence | Blocked |

## Safety and evidence boundaries

- No CA was started or configured, no certificate was issued, and no broker connection was attempted in this preflight.
- No serial write, reset, flash, erase, or eFuse operation was performed.
- No production CA, production credential, production trust anchor, or production tenant was used.
- Flash Encryption and Secure Boot remain inactive in the previously recorded hardware state. Do not bypass the production-security profile guard or change eFuses as part of this POC.
- The post-provisioning NVS/PHY readback remains unknown.
- M5.2.3 revocation propagation and the 60-second target remain outside this A3/A5 preflight.

## Acceptance decision

**Partial preflight pass only.** The uploaded CSR is valid and matches the recorded device identity/profile. A3 cannot proceed to meaningful device mTLS using this CSR because the corresponding Lab-safe private key was RAM-only and is cleared by the A1 session-end path. Implement the live-session certificate-return/install/mTLS flow, then generate a fresh CSR on the device for the actual A3 vertical slice. A4 still requires a compatible physical BLE client and a separately reviewed hardware procedure. A5 remains blocked until A3 and A4 evidence exists.
