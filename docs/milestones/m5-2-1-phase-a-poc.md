# M5.2.1 Phase A — ESP32 and PKI Software POC

**Status (2026-12-07):** isolated firmware/software POC on the dedicated branch. Not production enrollment, not hardware-accepted, and not approval to flash. The current Lab-safe profile is USB-UART serial-only. The separate production-security POC remains BLE ESP-IDF Unified Provisioning Security 2 with a unique per-device PoP/SRP password.

**Branch:** `feat/m5.2.1-phase-a-esp32-poc`.

**Scope:** compare the two firmware profiles, generate and validate a transient device CSR in Lab-safe software, and maintain the existing production-security PKI exploration separately. No physical test is claimed by this milestone report.

## Profiles and trust boundaries

### `lab-safe` (isolated test profile)

- Entry point: `firmware/m5_2_1_phase_a/main/app_main_lab_safe.c`; profile config/table live under `profiles/lab-safe/`.
- Transport: bounded USB-UART `SUPA1` serial frames. Wi-Fi credentials are hex-encoded; CRC32 detects accidental corruption but is **not authentication or encryption**. A cable/pin observer can recover credentials and a malicious sender can construct frames.
- Use only a controlled physical lab setup, isolated lab network, and disposable Wi-Fi credentials. Never use production devices, CA material, enrollment tokens, or production credentials.
- The source requests Wi-Fi RAM storage and `wifi_init.nvs_enable = 0`; Lab-safe sdkconfig disables Wi-Fi/NimBLE NVS and Secure Boot/Flash Encryption. No direct application NVS calls are present in the entry point. This does not prove that ESP-IDF system components (including PHY calibration) make no persistent writes; runtime behavior remains unverified.
- Firmware sets volatile operator-supplied time, generates an ephemeral UUID and P-256 key, validates a CSR, and emits only the public CSR over serial. The private key is not serialized or exported in source. Error/restart paths now perform ownership-aware, best-effort cleanup of application buffers, Wi-Fi resources/configuration, and event resources; driver-held credential/PHY cleanup and physical memory zeroization are not guaranteed. See the [teardown-hardening report](m5-2-1-lab-safe-teardown-hardening.md).
- The image stops at CSR output. It does not issue/install a certificate, enroll in the Device Registry, or connect to MQTT.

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

A separate disposable step-ca experiment issued a certificate for a **host-generated synthetic CSR**. This is not a certificate issued from firmware-generated hardware CSR and does not demonstrate device enrollment. The M5.2.0 Mosquitto mTLS POC is independent and uses its own temporary CA.

Android provisioning is not integrated. Espressif Android `lib-2.4.4` had a potential PoP logging issue in the previous review; it remains held pending remediation/review. Do not claim Android enrollment or production provisioning.

## Hardware status and safety gate

**Physical hardware tests: NOT RUN.** No serial/device access, flash/NVS/eFuse read or write, build artifact flashing, erase, or eFuse operation is included in this software/documentation review. No claim is made for on-device UART behavior, Wi-Fi connectivity or persistence, PHY/NVS behavior, time, key/CSR generation, reboot cleanup, BLE interoperability, wrong-PoP rejection, certificate installation, or MQTT mTLS.

**Recommendation: NO-GO to request flashing approval for the currently recorded board.** The operator has not supplied a persistent backup path for verification, and the board's actual partition table/firmware and baseline NVS contents have not been read/identified with a compatible read-only parser. Prior `/tmp` backup metadata is not a confirmed persistent backup. An unknown or undecryptable NVS state is not “clean.” If safe inspection is not possible, use another board whose clean baseline can be demonstrated.

Before a separate Product Owner request for a specific Lab-safe image, require: (1) operator-designated persistent backup outside the repository, verified as 4 MiB with the recorded SHA-256; (2) compatible read-only flash/layout/NVS inspection and disposition of any legacy data; (3) review of PHY/system writers, logging, error-path and teardown behavior; and (4) profile build/validator/size results for the exact intended commit. Flash approval must be explicit and separate. This document does not grant it. Do not weaken production-security, erase data, activate Flash Encryption/Secure Boot, write eFuses, or flash before all gates and separate approval.

See [pre-flash safety review](m5-2-1-preflash-safety-review.md), [hardware validation report](m5-2-1-hardware-validation.md), and [Lab-safe teardown-hardening report](m5-2-1-lab-safe-teardown-hardening.md) for the evidence and recorded board gates. Keep PR #13 Draft/unmerged; this milestone does not change or merge it.
