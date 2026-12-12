# M5.2.1 Phase A — ESP32 and PKI Software POC

**Status (2026-12-08):** Lab-safe physical POC is partially validated on the existing disposable ESP32 prototype: full 4 MiB reprovisioning, boot, USB-UART READY/PING, isolated-lab Wi-Fi association, operator-confirmed UTC SYNC, on-device ephemeral ECDSA P-256 key generation, CSR capture, and offline CSR profile verification are recorded. This is not production enrollment or hardware security acceptance. Post-provisioning NVS/PHY readback remains unavailable; BLE Security 2/PoP, CA issuance, certificate installation, and MQTT mTLS remain unvalidated. This continuation added a software-only Registry ACL renderer and connected it to the disposable Mosquitto mTLS POC; it does not provide production Registry-to-broker synchronization or ESP32 mTLS. The existing captured CSR's matching private key was cleared at the A1 session end, so it is not a usable credential for device mTLS. The separate production-security BLE profile is not approved to flash because its Flash Encryption precondition is not met by the recorded eFuse state.

**Branch:** `feat/m5.2.1-phase-a-esp32-poc`.

**Scope:** maintain distinct Lab-safe USB-UART and production-security BLE provisioning profiles; validate the Lab-safe device-generated CSR path on the prototype; and develop the CA-neutral backend enrollment contract. Physical evidence is limited to the exact actions listed below. No production PKI, production enrollment, or production deployment is approved.

## Profiles and trust boundaries

### `lab-safe` (isolated test profile)

- Entry point: `firmware/m5_2_1_phase_a/main/app_main_lab_safe.c`; profile config/table live under `profiles/lab-safe/`.
- Transport: bounded USB-UART `SUPA1` serial frames. Wi-Fi credentials are hex-encoded; CRC32 detects accidental corruption but is **not authentication or encryption**. A cable/pin observer can recover credentials and a malicious sender can construct frames.
- Use only a controlled physical lab setup, isolated lab network, and disposable Wi-Fi credentials. Never use production devices, CA material, enrollment tokens, or production credentials.
- The source requests Wi-Fi RAM storage and `wifi_init.nvs_enable = 0`; Lab-safe sdkconfig disables Wi-Fi/NimBLE NVS and Secure Boot/Flash Encryption. No direct application NVS calls are present in the entry point. Physical testing observed RF calibration writes to the PHY partition during Wi-Fi initialization. Post-provisioning NVS/PHY readback is unavailable, so the current persisted contents and any credential copies cannot be determined.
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

## Physical hardware evidence and safety boundary

**Lab-safe physical validation: PARTIAL, with the exact stages below.** The Product Owner authorized use of the existing prototype, verification of its persistent backup, full 4 MiB flash erase, Lab-safe installation, and the subsequent Lab-safe provisioning/CSR test. The backup at `/mnt/data/Dataku/Coding/backup/esp32-baseline.bin` was verified as 4,194,304 bytes, mode `0600`, SHA-256 `5c445340104288e93616845e69bc3d499c515c5b489da45ad168af08b2526d8d`. It remains outside Git. No physical hardware operation was performed during this A3/A4 software continuation; the physical evidence below is from the earlier separately authorized Lab-safe work.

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

The device-generated CSR is not yet a certificate. The earlier step-ca experiment issued a certificate only for a host-generated synthetic CSR. The physically captured CSR passed profile verification but its matching RAM-only private key was cleared by the A1 session-end path; it cannot demonstrate device mTLS. A2/A2.1 provide CA-neutral backend software contracts and pending credential metadata only; they do not implement a concrete CA adapter or worker.

## A3/A4 software slice evidence and remaining gates

- **A3.1 Registry:** `render_mqtt_device_acl` is deterministic and fail-closed for inactive tenants, unassigned/non-active devices, and absent, pending, expired, or revoked certificate credentials. Backend tests verify this policy. The disposable harness consumes the rendered ACLs; production Mosquitto publishing/synchronization is not implemented. The existing mTLS principal resolver remains a post-transport-verification Registry lookup.
- **A3.2 disposable issuance/profile:** host-generated temporary device certificates in the isolated broker POC are validated for chain, CSR public-key match, immutable UUID CN, exact URI SAN, P-256, `clientAuth`-only EKU, digitalSignature-only KeyUsage, and bounded validity. This is not a real issuance adapter and uses no production CA.
- **A3.3 MQTT:** the software POC verifies broker mTLS and Registry-rendered ACL behavior using disposable SQLite Registry records and host-generated synthetic client keys. Acceptance still requires a fresh CSR from an ESP32-held private key, a firmware certificate-return/install path, ESP32-to-broker mTLS, and the production Registry-to-broker synchronization path.
- **A4 Android 17:** no Android provisioning client/native Security 2 implementation or physical correct/wrong-PoP tests were added. Acceptance requires safe client selection/review (especially PoP handling/logging), Android 17 BLE Security 2 interoperability, and documented correct-PoP success plus wrong-PoP rejection on physical hardware.

## Remaining Phase A acceptance gates

1. Physical BLE ESP-IDF Unified Provisioning Security 2 interoperability and unique per-device PoP (including wrong-PoP rejection) remain unvalidated.
2. A concrete isolated test-CA adapter and issuance flow must accept a fresh live-session device CSR, verify the returned chain/profile and key match, and install the certificate without exporting the private key.
3. The device must establish mTLS to an isolated Mosquitto broker using its own installed certificate, with identity bound to the Device Registry and broker ACL.
4. Revocation propagation, active MQTT session termination, and the 60-second target require separate end-to-end proof; A2.1 issuer-side recovery is not that proof.

ADR-019 remains Proposed. Step-ca and Vault PKI remain candidates, not a final CA decision. Production trust anchors, CA key custody, eFuse hardening, production enrollment, and deployment require separate architecture and Product Owner approval. Do not proceed to physical reset/flash/eFuse activity without specific separate authorization. Software tests and CI establish software behavior only; they do not complete A3 or A4. Keep PR #13 Draft/open/unmerged until its agreed review and acceptance gates are complete.

See [A3–A5 execution plan](m5-2-1-a3-a5-execution-plan.md), [A3 CSR intake and device-key continuity preflight](m5-2-1-a3-csr-intake-preflight.md), [pre-flash safety review](m5-2-1-preflash-safety-review.md), [hardware validation report](m5-2-1-hardware-validation.md), and [Lab-safe teardown-hardening report](m5-2-1-lab-safe-teardown-hardening.md) for the evidence and recorded board gates.
