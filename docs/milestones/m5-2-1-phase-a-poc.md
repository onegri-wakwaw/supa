# M5.2.1 Phase A — ESP32 and PKI Software POC

**Status (2026-12-08):** isolated software POC on the dedicated branch. A1 session teardown and A2/A2.1 enrollment/revocation recovery software are implemented. A3.1 has a software-only Registry identity/ACL renderer and tests; A3.2 has temporary host-side CA/profile validation; A3.3 has a separate software Mosquitto mTLS/ACL POC. The A3 vertical slice is **not complete**: there is no firmware certificate installation, no production Registry-to-broker ACL synchronization, and no actual ESP32-to-broker mTLS test. A4 Android 17 BLE Security 2 tests with correct and incorrect PoP are **not run**. Not production enrollment, not hardware-accepted, and not approval to flash. The current Lab-safe profile is USB-UART serial-only. The separate production-security POC remains BLE ESP-IDF Unified Provisioning Security 2 with a unique per-device PoP/SRP password.

**Branch:** `feat/m5.2.1-phase-a-esp32-poc`.

**Scope:** compare the two firmware profiles, generate and validate a transient device CSR in Lab-safe software, and maintain the existing production-security PKI exploration separately. No physical test is claimed by this milestone report.

## Profiles and trust boundaries

### `lab-safe` (isolated test profile)

- Entry point: `firmware/m5_2_1_phase_a/main/app_main_lab_safe.c`; profile config/table live under `profiles/lab-safe/`.
- Transport: bounded USB-UART `SUPA1` serial frames. Wi-Fi credentials are hex-encoded; CRC32 detects accidental corruption but is **not authentication or encryption**. A cable/pin observer can recover credentials and a malicious sender can construct frames.
- Use only a controlled physical lab setup, isolated lab network, and disposable Wi-Fi credentials. Never use production devices, CA material, enrollment tokens, or production credentials.
- The source requests Wi-Fi RAM storage and `wifi_init.nvs_enable = 0`; Lab-safe sdkconfig disables Wi-Fi/NimBLE NVS and Secure Boot/Flash Encryption. No direct application NVS calls are present in the entry point. This does not prove that ESP-IDF system components (including PHY calibration) make no persistent writes; runtime behavior remains unverified.
- Firmware sets volatile operator-supplied time, generates an ephemeral UUID and P-256 key, validates a CSR, and emits only the public CSR over serial. The private key is not serialized or exported in source. Error/restart paths now perform ownership-aware, best-effort cleanup of application buffers, Wi-Fi resources/configuration, and event resources; driver-held credential/PHY cleanup and physical memory zeroization are not guaranteed. See the [teardown-hardening report](m5-2-1-lab-safe-teardown-hardening.md).
- The image stops at CSR output. It does not issue/install a certificate, enroll in the Device Registry, or connect to MQTT. Therefore the CSR-backed RAM-only enrollment path has not been demonstrated on hardware.

### `production-security` (separate POC path)

- Retains BLE ESP-IDF Unified Provisioning with Security 2 and unique per-device PoP/SRP password handling in the existing production-security source/profile. Its historical POC used encrypted NVS for its identity/provisioning state.
- Production-security is still a POC, not approved manufacturing or production enrollment. Its build guard requires Flash Encryption already enabled; the previously recorded board had Flash Encryption and Secure Boot disabled. Do not flash this profile, remove its guard, burn eFuses, or change the security defaults as a shortcut.
- BLE Security 2 and unique PoP belong to this profile; they are not properties of `lab-safe`. No new physical Security 2 interoperability or wrong-PoP test is claimed here.

ADR-019 remains Proposed. Production CA/operator selection, bootstrap trust, authorization, issuance, renewal, rotation, and revocation decisions remain open. The separate [M5.2.1-A2 Secure Enrollment slice](m5-2-1-a2-secure-enrollment.md) defines a CA-neutral backend contract and pending-credential binding only; it is not production issuance or physical device enrollment. See [device certificate provisioning](../architecture/device-provisioning.md), [profile design and trust boundary](../architecture/esp32-lab-safe-profile.md), and the [Lab-safe consistency/security audit](m5-2-1-lab-safe-consistency-audit.md).

## Software implementation and evidence

The branch has separate profile defaults, partition tables, build directories, validators, host tests, and bootloader-size guards. The build wrapper blocks flash/erase/eFuse write subcommands. Build evidence is software evidence only.

A prior recorded GitHub Actions run #573 passed seven jobs, including both ESP-IDF 5.5.2 profile builds and host tests: [run #573](https://github.com/onegri-wakwaw/supa/actions/runs/47767668121). Its recorded sizes were:

| Profile | Bootloader | Limit | Headroom | Application | Factory partition |
|---|---:|---:|---:|---:|---:|
| `production-security` | `0x6ef0` | `0x7000` | `0x110` | `0x103600` | `0x200000` |
| `lab-safe` | `0x66c0` | `0x7000` | `0x940` | `0xfd9b0` | `0x200000` |

These are historical CI measurements; fresh software validation and the evidence boundary are recorded in the linked consistency audit. Keep the bootloader headroom guard at least `0x100`. Production-security has only `0x10` bytes more than that floor; treat growth as a size risk, not a reason to weaken the guard.

A separate disposable step-ca experiment issued a certificate for a **host-generated synthetic CSR**. This is not a certificate issued from firmware-generated hardware CSR and does not demonstrate device enrollment. The isolated Mosquitto mTLS POC uses a temporary CA; its host-generated device fixtures pass the repository certificate-profile validator. The broker harness now seeds a fresh synthetic Registry and consumes the same ACL renderer tested by the backend. Registry credential revocation, re-render, and live ACL reload are exercised in the harness, but production synchronization/publishing, monitoring, and recovery remain future work.

Android provisioning remains unimplemented. For A4 preparation, the production-security source/profile and Android toolchain were reviewed, but no Android 17 device interaction occurred. The previously reviewed Espressif Android `lib-2.4.4` potential PoP logging issue remains a blocker for secret-bearing tests pending remediation and review. Do not claim Android enrollment, correct/wrong-PoP rejection, or production provisioning.

## Hardware status and safety gate

**Physical hardware tests: NOT RUN.** No serial/device access, flash/NVS/eFuse read or write, build artifact flashing, erase, or eFuse operation was performed for this A3/A4 software work. The existing hardware record is historical and partial; no fresh physical result is claimed. No claim is made for on-device UART behavior, Wi-Fi connectivity or persistence, PHY/NVS behavior, time, key/CSR generation, reboot cleanup, BLE interoperability, Android 17 correct/wrong-PoP rejection, certificate installation, or ESP32-to-broker MQTT mTLS.

**Recommendation: NO-GO to request flashing approval for the currently recorded board.** The operator has not supplied a persistent backup path for verification, and the board's actual partition table/firmware and baseline NVS contents have not been read/identified with a compatible read-only parser. Prior `/tmp` backup metadata is not a confirmed persistent backup. An unknown or undecryptable NVS state is not “clean.” If safe inspection is not possible, use another board whose clean baseline can be demonstrated.

Before a separate Product Owner request for a specific Lab-safe image, require: (1) operator-designated persistent backup outside the repository, verified as 4 MiB with the recorded SHA-256; (2) compatible read-only flash/layout/NVS inspection and disposition of any legacy data; (3) review of PHY/system writers, logging, error-path and teardown behavior; and (4) profile build/validator/size results for the exact intended commit. Flash approval must be explicit and separate. This document does not grant it. Do not weaken production-security, erase data, activate Flash Encryption/Secure Boot, write eFuses, or flash before all gates and separate approval.

## A3/A4 software slice evidence and exit gates

- **A3.1 Registry:** `render_mqtt_device_acl` is deterministic and fail-closed for inactive tenants, unassigned/non-active devices, and absent, pending, expired, or revoked certificate credentials. Backend tests verify this policy. The renderer is not connected to production Mosquitto publishing/synchronization; only the disposable harness consumes rendered ACLs. The existing mTLS principal resolver remains a post-transport-verification Registry lookup.
- **A3.2 disposable issuance/profile:** host-generated temporary device certificates in the isolated broker POC are now validated for chain, CSR public-key match, immutable UUID CN, exact URI SAN, P-256, `clientAuth`-only EKU, digitalSignature-only KeyUsage, and bounded validity. This is not a real issuance adapter and uses no production CA.
- **A3.3 MQTT:** the software POC verifies broker mTLS and Registry-rendered ACL behavior using disposable SQLite Registry records and host-generated synthetic client keys. Acceptance still requires an actual ESP32-held private key, firmware-installed certificate, ESP32-to-broker mTLS, and the production Registry-to-broker synchronization path; these have not occurred.
- **A4 Android 17:** no Android provisioning client/native Security 2 implementation or physical correct/wrong-PoP tests were added. Acceptance requires safe client selection/review (especially PoP handling/logging), Android 17 BLE Security 2 interoperability, and documented correct-PoP success plus wrong-PoP rejection on physical hardware.

Software tests and CI establish only software behavior. Do not call A3 complete before its physical mTLS test or A4 complete before its physical Android PoP tests. Any future physical work that resets, erases, flashes, or writes serial needs separate explicit approval; the protected backup and production-security requirements remain unchanged.

See [pre-flash safety review](m5-2-1-preflash-safety-review.md), [hardware validation report](m5-2-1-hardware-validation.md), and [Lab-safe teardown-hardening report](m5-2-1-lab-safe-teardown-hardening.md) for the evidence and recorded board gates. Keep PR #13 Draft/unmerged; this milestone does not change or merge it.
