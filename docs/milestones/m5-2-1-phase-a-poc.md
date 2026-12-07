# M5.2.1 Phase A — ESP32 and PKI Software POC

**Status (2026-12-08):** Lab-safe physical POC is partially validated on the existing disposable ESP32 prototype: full 4 MiB reprovisioning, boot, USB-UART READY/PING, isolated-lab Wi-Fi association, operator-confirmed UTC SYNC, on-device ephemeral ECDSA P-256 key generation, CSR capture, and offline CSR profile verification are recorded. This is not production enrollment or hardware security acceptance. Post-provisioning NVS/PHY readback remains unavailable; BLE Security 2/PoP, CA issuance, certificate installation, and MQTT mTLS remain unvalidated. The separate production-security BLE profile is not approved to flash because its Flash Encryption precondition is not met by the recorded eFuse state.

**Branch:** `feat/m5.2.1-phase-a-esp32-poc`.

**Scope:** maintain distinct Lab-safe USB-UART and production-security BLE provisioning profiles; validate the Lab-safe device-generated CSR path on the prototype; and develop the CA-neutral backend enrollment contract. Physical evidence is limited to the exact actions listed below. No production PKI, production enrollment, or production deployment is approved.

## Profiles and trust boundaries

### `lab-safe` (isolated test profile)

- Entry point: `firmware/m5_2_1_phase_a/main/app_main_lab_safe.c`; profile config/table live under `profiles/lab-safe/`.
- Transport: bounded USB-UART `SUPA1` serial frames. Wi-Fi credentials are hex-encoded; CRC32 detects accidental corruption but is **not authentication or encryption**. A cable/pin observer can recover credentials and a malicious sender can construct frames.
- Use only a controlled physical lab setup, isolated lab network, and disposable Wi-Fi credentials. Never use production devices, CA material, enrollment tokens, or production credentials.
- The source requests Wi-Fi RAM storage and `wifi_init.nvs_enable = 0`; Lab-safe sdkconfig disables Wi-Fi/NimBLE NVS and Secure Boot/Flash Encryption. No direct application NVS calls are present in the entry point. Physical testing observed RF calibration writes to the PHY partition during Wi-Fi initialization. Post-provisioning NVS/PHY readback is unavailable, so the current persisted contents and any credential copies cannot be determined.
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

## Physical hardware evidence and safety boundary

**Lab-safe physical validation: PARTIAL, with the exact stages below.** The Product Owner authorized use of the existing prototype, verification of its persistent backup, full 4 MiB flash erase, Lab-safe installation, and the subsequent Lab-safe provisioning/CSR test. The backup at /mnt/data/Dataku/Coding/backup/esp32-baseline.bin was verified as 4,194,304 bytes, mode 0600, SHA-256 5c445340104288e93616845e69bc3d499c515c5b489da45ad168af08b2526d8d. It remains outside Git.

| Stage | Evidence/status |
|---|---|
| Full flash erase and Lab-safe bootloader/table/app installation | Completed; write verification passed |
| Boot and USB-UART READY/PING | Completed after UART nonblocking-read fix |
| Isolated-lab Wi-Fi association | Completed using disposable lab credentials |
| Operator-confirmed UTC SYNC | Completed; volatile clock readback passed |
| On-device ephemeral P-256 key and CSR | Completed; public CSR captured outside Git |
| CSR profile verification | Passed: CN/UUID, P-256, ECDSA-SHA256, exactly one matching URI SAN, CSR self-signature |
| Post-provisioning NVS/PHY inspection | Partial; no-reset ROM synchronization failed; no reset was performed; current NVS/PHY contents remain unknown |
| Production BLE Security 2 / unique PoP | Not physically validated |
| CA issuance from this ESP32 CSR / certificate installation | Not performed |
| ESP32-to-Mosquitto MQTT mTLS | Not performed |

The pre-provisioning PING-only NVS readback had six empty pages and 756 empty entries. It is not a post-provisioning measurement. Wi-Fi driver initialization wrote RF calibration data to the PHY partition. Do not infer clean NVS, no persistence, or erasure of driver/RAM copies. See [physical reprovisioning](m5-2-1-lab-safe-physical-reprovisioning.md) and [post-provisioning read-only inspection](m5-2-1-post-provisioning-read-only-inspection.md).

The separate production-security profile requires Flash Encryption already enabled and configures encrypted NVS/key protection. The recorded eFuse state has Flash Encryption and Secure Boot inactive; no eFuse state was changed. Do not remove the bootloader guard, activate eFuses, or flash this profile as a shortcut. Lab-safe reprovisioning does not satisfy production-security acceptance.

The device-generated CSR is not yet a certificate. A separate disposable step-ca experiment issued a certificate only for a host-generated synthetic CSR; it is not evidence of issuance for this ESP32 identity. A2/A2.1 provide CA-neutral backend software contracts and pending credential metadata only; they do not implement a concrete CA adapter or worker.

## Remaining Phase A acceptance gates

1. Physical BLE ESP-IDF Unified Provisioning Security 2 interoperability and unique per-device PoP (including wrong-PoP rejection) remain unvalidated.
2. A concrete isolated test-CA adapter and issuance flow must accept the CSR generated by the device, verify the returned chain/profile, and install the certificate without exporting the private key.
3. The device must establish mTLS to an isolated Mosquitto broker using its own installed certificate, with identity bound to the Device Registry and broker ACL.
4. Revocation propagation, active MQTT session termination, and the 60-second target require separate end-to-end proof; A2.1 issuer-side recovery is not that proof.

ADR-019 remains Proposed. Step-ca and Vault PKI remain candidates, not a final CA decision. Production trust anchors, CA key custody, eFuse hardening, production enrollment, and deployment require separate architecture and Product Owner approval. Keep PR #13 Draft/open/unmerged until its agreed review and acceptance gates are complete.


## A3–A5 execution sequence

The Product Owner approved the staged execution of **A3 (isolated CA issuance and ESP32-to-Mosquitto mTLS), A4 (physical BLE Security 2 and unique PoP validation), and A5 (end-to-end negative testing, evidence reconciliation, and final Phase A review)**. The detailed scope, exit criteria, and blockers are recorded in the [A3–A5 execution plan](m5-2-1-a3-a5-execution-plan.md).

Approval of this sequence is not evidence that these gates have passed, nor blanket authorization for additional hardware resets/flashing/eFuse changes. The actual ESP32 CSR is currently outside the repository on the user's workstation; the prior step-ca issuance used a host-generated synthetic CSR only. The laptop has no Bluetooth adapter, and the production-security profile's Flash Encryption precondition is not met by the recorded board state. Preserve these as explicit blockers until their required inputs and separate hardware approvals are available.
