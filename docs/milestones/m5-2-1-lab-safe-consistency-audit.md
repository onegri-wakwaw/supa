# M5.2.1 Lab-safe Consistency, Source Security, and Software Validation Audit

**Audit date:** 2026-12-07
**Branch:** `feat/m5.2.1-phase-a-esp32-poc`
**Scope:** reconcile M5.2.1 profile documentation; statically audit the Lab-safe entry point; build and run host-side software checks with ESP-IDF 5.5.2. Physical device access was prohibited and not performed.

## Status and recommendation

**Software validation: PASS for the builds and host tests listed below. Physical/hardware acceptance: NOT RUN. Flashing: NO-GO.** These software results do not demonstrate UART/Wi-Fi behavior on silicon, baseline NVS cleanliness, or hardware security.

The persistent-backup path has not been provided or verified. The actual board partition table/firmware and baseline NVS contents remain unknown; no compatible read-only NVS inspection has been performed. Preserve the existing safety gate: do not seek flashing approval until the persistent backup is verified and NVS inspection is complete. Then obtain separate explicit Product Owner approval for the specific Lab-safe image. This audit grants no hardware or flashing approval.

## Documentation reviewed and reconciled

| Document | Audit result |
|---|---|
| [`architecture/esp32-lab-safe-profile.md`](../architecture/esp32-lab-safe-profile.md) | Replaced the stale proposal/history mix with the current USB-UART Lab-safe behavior, trust boundary, source-level limits, separate production-security path, test evidence and physical gate. Explicitly supersedes previous claims that Lab-safe itself uses BLE Security 2, `custom-data`, SRP verifier bootstrap, or BLE time exchange. |
| [`milestones/m5-2-1-phase-a-poc.md`](m5-2-1-phase-a-poc.md) | Reconciled the milestone summary and removed old current-state claims conflating Lab-safe serial with production BLE/Security 2. Separates software evidence, historical CI measurements, host-only CA experiment, hardware status, and NO-GO prerequisites. |
| [`architecture/device-provisioning.md`](../architecture/device-provisioning.md) | Clarified that this is the target production-security design; it distinguishes BLE/Security 2/unique per-device PoP from Lab-safe USB-UART and explicitly denies Lab-safe enrollment/production status. |
| [`milestones/m5-2-device-connectivity.md`](m5-2-device-connectivity.md) | Updated the obsolete status “M5.2.1 onward has not started” and added the Lab-safe/production transport boundary. |
| [`milestones/m5-2-1-preflash-safety-review.md`](m5-2-1-preflash-safety-review.md) | Marked its BLE-vs-UART discrepancy as a historical snapshot now resolved by this audit; its backup/NVS NO-GO is unchanged. |
| [`milestones/m5-2-1-hardware-validation.md`](m5-2-1-hardware-validation.md) | Clarified that its Flash Encryption boot refusal describes the production-security snapshot; Lab-safe is a distinct, untested profile. No historical hardware facts were re-read or represented as new evidence. |
| [`docs/README.md`](../README.md) | Added links to this audit, pre-flash review, and hardware validation report. |

The production-security POC remains a distinct BLE ESP-IDF Unified Provisioning Security 2 flow with a unique per-device proof-of-possession/SRP password. The Lab-safe profile is serial-only, does not use BLE/Security 2/PoP, and is restricted to a physically controlled lab, an isolated network, and disposable credentials. CRC32 is an unkeyed corruption check, **not** authentication or encryption; hex encoding does not hide Wi-Fi credentials.

## Lab-safe source security review

Reviewed `firmware/m5_2_1_phase_a/main/app_main_lab_safe.c`, its host helper/tests, Lab-safe sdkconfig/defaults, partition table, build wrapper, and profile validator. The statements below are source/configuration observations only.

### Observed controls

- Bounded serial frames, CRC32 comparison, strict field/hex lengths, and Wi-Fi payload validation are present. The host helper does not put the Wi-Fi password in command-line arguments; this is not an end-to-end memory-secrecy guarantee.
- Application requests `WIFI_STORAGE_RAM`, sets `wifi_init.nvs_enable = 0`, and Lab-safe sdkconfig disables `CONFIG_ESP_WIFI_NVS_ENABLED`; no direct NVS API calls or NVS erase/reset calls were found in the Lab-safe entry point.
- The application `wifi_config_t` copy is zeroized after `esp_wifi_set_config()`. The source does not explicitly clear the Wi-Fi driver’s in-memory configuration after connection failure/disconnect. Driver teardown/credential clearing is a follow-up item.
- UUID and P-256 key are generated in RAM; source does not PEM-serialize or export the private key. CSR subject, SAN, public/private key match and signature are checked before the public CSR is emitted.
- UART reads now have a bounded 120-second deadline, short disconnect-monitoring polls, line-size and NUL checks. Invalid/read UART frame, parser, or time-input paths zeroize application-owned line/body/config/CSR/key context before reporting `INPUT_REJECTED` and taking the controlled restart path. An oversized Wi-Fi frame also zeroizes its temporary formatted payload before returning. Host static-source tests cover these source paths; they are not runtime RAM, panic, UART-capture, or hardware tests.
- Source logs status/events and a CSR digest; the reviewed Lab-safe path does not intentionally print the Wi-Fi password or private key. Static inspection is not proof that panic/core-dump or platform logging can never expose RAM.

### Findings and open security risks

1. **Serial is plaintext and unauthenticated.** Wi-Fi credentials are hex-encoded in serial frames. A CRC32 can be recomputed by an active sender. Limit use to a controlled cable/pin-access boundary, isolated lab network, and disposable credentials.
2. **No broad “zero flash writes” claim is supported.** The app has no direct NVS calls and opts out of Wi-Fi NVS, but PHY calibration/system persistence was not audited through runtime or flash readback. Lab NVS is plaintext and must never be treated as secret storage.
3. **Teardown is best-effort, not a verified erasure guarantee.** Error and controlled restart paths clear application-owned buffers and attempt ownership-aware event/Wi-Fi/netif cleanup; the shutdown handler repeats this cleanup for controlled `esp_restart()`. The code requests Wi-Fi disconnect and stop, then applies an empty STA config in RAM before deinit. API failures are logged and can leave resources until reset. This does not prove that Wi-Fi driver/internal copies, PHY calibration state, or other system-owned data are erased. The private key remains resident while CSR-ready, but is included in application cleanup on controlled failure/restart; physical memory cleanup is untested. Python immutable password/string and serial buffers have no secure-zeroization guarantee.
4. **Time is operator-supplied.** It is volatile and bounded in source, but the serial CRC does not authenticate the timestamp or the host; laptop time correctness is an operational assumption.
5. **No certificate/MQTT integration exists in Lab-safe.** Firmware stops at public CSR output. No certificate issuance from an ESP32-produced CSR, certificate installation, registry enrollment, or MQTT mTLS is claimed.
6. **Production/Android concerns remain separate.** Android provisioning remains held due the previously recorded possible PoP logging issue in Espressif `lib-2.4.4`. This audit did not change or validate Android/production enrollment behavior.

The source-level UART error-path cleanup and truthful persistence/log wording were corrected in this audit; teardown does not call NVS erase/reset APIs and makes no claim to erase driver-held or PHY/system data. See the separate [teardown-hardening report](m5-2-1-lab-safe-teardown-hardening.md) for scope, API ordering, tests, and residual risks. No transport, architecture, or production-security behavior was weakened or changed.

## Software validation performed

All checks used the isolated POC worktree and Docker image `espressif/idf:v5.5.2` (image ID `sha256:05cbfc42ed2e987b8026722c15bf1d8523d3e4fd1b4ac04d2e4056f5e0918b99`). Both explicit profile builds and their validators completed successfully. The size guard retained its required `0x100` minimum.

| Profile | Build/validation | Bootloader / limit / headroom | Application / factory / free |
|---|---|---|---|
| `production-security` | PASS | `0x6ef0` / `0x7000` / `0x110` | `0x103600` / `0x200000` / `0xfca00` |
| `lab-safe` | PASS | `0x66c0` / `0x7000` / `0x940` | `0xb9170` / `0x200000` / `0x146e90` |

The production-security bootloader is only `0x10` above the enforced `0x100` minimum; retain this as a growth/release risk, not a reason to lower the guard. The Lab-safe app size is the fresh local build result and differs from historical CI #573; use the measurements above for this source/build run. All are software build sizes, not flash readback.

Host checks in the pinned IDF environment: `py_compile` passed for `send_lab_wifi.py` and `validate_lab_certificate.py`; **58/58 unittest tests passed** across CSR validation, Security 2 helper/generator, size guard, profile validation, Lab-safe source rules, serial client/protocol, operator time helper, and lab-certificate validator. New Lab-safe source-policy assertions cover cleanup ordering/idempotence, controlled restart/shutdown paths, application-buffer cleanup, and absence of NVS erase/reset or driver/PHY erasure claims. No full GitHub Actions run was started by this audit.

Not run: backend/Django/PostgreSQL, Android, Mosquitto integration, full repository CI, or physical tests. These are outside the firmware-specific validation performed here; historical CI run #573 remains historical evidence, not a new run.

## Tests explicitly not performed

No serial port was opened; no chip command, flash read, partition read, NVS parser, eFuse read/write, flash write/erase, flash, or Wi-Fi/network operation occurred. No backup was searched for, copied, opened, or hash-verified in this audit. In particular, the previously reported file under `/tmp` does not establish a persistent operator-designated backup.

Untested physical behaviors include serial framing/credential exposure, malformed-input and panic behavior, Wi-Fi association and RAM-only storage, PHY/NVS writes, flash canary/readback, operator clock accuracy, device-generated CSR capture/validation, Wi-Fi failure teardown, key/credential zeroization and reboot behavior, and production BLE Security 2/unique-PoP interoperability or wrong-PoP rejection.

## Required next gates

1. Operator supplies the absolute path of a persistent secure backup outside the repository. Verify the expected exact 4 MiB length and recorded SHA-256 there; do not inspect or commit its contents.
2. Only after backup verification, plan read-only flash/layout identification and NVS inspection using the actual device partition table and a compatible parser. Unknown or undecryptable NVS is not clean. If safe inspection is impossible, choose a separate board with a provably clean baseline.
3. Resolve PHY/system-writer scope and RAM teardown/logging findings; review the exact image and restore plan.
4. Obtain a separate, explicit Product Owner authorization for the specific Lab-safe image after all gates pass. Until then: **NO-GO; do not flash, erase, access serial, or alter eFuses.**

No changes were made to `main`, PR #12, PR #13 status, M5.1, M5.2.0, local configuration checkout, or `backend/db.sqlite3`. No commit or push is included in this audit.
