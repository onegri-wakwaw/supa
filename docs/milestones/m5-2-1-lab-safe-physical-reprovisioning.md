# M5.2.1 — Lab-safe Physical Reprovisioning

**Initial checkpoint status: PARTIALLY COMPLETED.** At the time of the initial reprovisioning run, the authorized full 4 MiB erase and Lab-safe image installation were completed and the firmware passed USB-UART READY/PING/READY. Wi-Fi/SYNC/key/CSR stages were not attempted in that initial run because disposable credentials had not yet been supplied. A later separately authorized session completed Wi-Fi association, UTC SYNC, on-device P-256 key generation, and CSR capture; see the follow-up section at the end of this report. This is not production-security validation or authorization for CA issuance or MQTT mTLS.

## Authorization and safety scope

The Product Owner explicitly authorized a full flash erase, replacement partition table, Lab-safe firmware installation, and physical testing on this board for this task. The earlier checkpoint's claim that an instruction conflict prohibited firmware execution was mistaken and is corrected here. That mistaken claim did not prevent the erase, write, or test actions recorded below.

Scope of this initial run remained limited to Lab-safe ESP32 firmware under ESP-IDF 5.5.2 and the USB-UART interface. No eFuse/security-state change, production firmware or credentials, production CA, CA issuance, or MQTT mTLS was used. At this initial checkpoint no disposable isolated-lab Wi-Fi credentials had been supplied, so no Wi-Fi/SYNC/CSR input was sent in that run; a later separately authorized session is recorded in the follow-up section. The permanent backup was not overwritten, moved, content-inspected, or added to Git. Raw flash/NVS captures and temporary test scripts remain outside the repository in `/tmp/supa-m521-preflight/`; they are not part of this report or Git.

## Repository and target

- Repository: `onegri-wakwaw/supa`.
- Branch: `feat/m5.2.1-phase-a-esp32-poc`.
- Worktree: `/tmp/supa-m521-phase-a`.
- Target: CP210x USB-UART `/dev/serial/by-id/usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0` (resolved to `/dev/ttyUSB0`).
- Chip: ESP32-D0WD-V3 revision 3.1; 40 MHz crystal; 4 MiB flash.
- Module marking ESP32-WROOM-32U was not visually verified.

## Backup verification

The operator-designated persistent backup was rechecked before the device write:

| Property | Result |
|---|---|
| Path | `/mnt/data/Dataku/Coding/backup/esp32-baseline.bin` |
| Size | `4,194,304` bytes (4 MiB) |
| SHA-256 | `5c445340104288e93616845e69bc3d499c515c5b489da45ad168af08b2526d8d` |
| Reference match | Yes |
| Mode | `0600` |

## Build and installed image

The Lab-safe profile was built with ESP-IDF 5.5.2. A focused source change replaced the Lab-safe UART `select()` polling path with nonblocking UART reads and a 10 ms FreeRTOS delay while preserving the bounded frame deadline and disconnect check. This avoids repeated VFS `select()` semaphore allocation in the observed path. The source change is limited to `firmware/m5_2_1_phase_a/main/app_main_lab_safe.c`; its source-policy test was updated accordingly.

The build/profile validator passed with Lab-safe selected. Flash Encryption, Secure Boot V2, NVS encryption, Wi-Fi NVS persistence, and NimBLE NVS persistence remain disabled in the generated Lab-safe configuration. The profile's parser-validated partition table is:

| Name | Type/subtype | Offset | Size |
|---|---|---:|---:|
| `nvs` | data/nvs | `0x9000` | `0x6000` (24 KiB) |
| `phy_init` | data/phy | `0xf000` | `0x1000` (4 KiB) |
| `factory` | app/factory | `0x20000` | `0x200000` (2 MiB) |

Bootloader remains at `0x1000`, partition table at `0x8000`, and factory app at `0x20000`; DIO/40 MHz/4 MiB settings were used. The bootloader size is `0x66c0`, retaining `0x940` bytes of headroom under the `0x7000` limit. The current rebuilt app size is `0xb8da0`, within the 2 MiB factory partition.

The first installation wrote the Lab-safe bootloader, table, and app after the authorized erase. Following the UART fix, only the replacement app image was written at `0x20000`; the bootloader and partition table were not rewritten in this second update. Esptool write verification succeeded, and a later `verify-flash` against the current app image succeeded. Current app SHA-256: `aa93614351ebf6144904ebed5171be48edcd71ce88c6cef2ae06295998770c26`. The table remains parser-valid with NVS `0x9000/24K`, PHY `0xf000/4K`, and factory `0x20000/2M`.

## Physical actions and results

### Full flash erase and installation

- Full 4 MiB flash erase completed successfully using esptool's stub (`Flash memory erased successfully`). The earlier ROM-only erase attempt failed because the ROM does not implement `erase_flash`; that failed attempt did not erase the chip. The subsequent stub erase succeeded.
- Lab-safe bootloader, partition table, and app were written at `0x1000`, `0x8000`, and `0x20000`, respectively. Esptool write verification passed.
- After the UART reader change, only the Lab-safe app at `0x20000` was replaced; write verification and later independent `verify-flash` passed.
- No eFuse command that changes security state was run.

### Boot and USB-UART

- Lab-safe firmware booted from factory offset `0x20000`. UART boot logs reported ESP-IDF 5.5.2, DIO, 40 MHz, 4 MiB flash, the expected partition table, and `SUPA1|READY|LAB_SERIAL_ONLY`.
- Initial PING attempts against the pre-fix app did **not** complete reliably. The device reported a Task Watchdog event with the main task in the UART/VFS `select()` read path; no Wi-Fi/SYNC/CSR frame was sent. A first ad-hoc frame also had a newline-construction defect, so that attempt was not valid evidence of protocol behavior.
- The Lab-safe UART reader was then changed to nonblocking `read()` plus `vTaskDelay(pdMS_TO_TICKS(10))`; the existing 120-second deadline, Wi-Fi disconnect handling, and frame checks were retained.
- After the app-only update, a bounded test held DTR/RTS inactive, observed boot and READY, sent one CRC32-valid `SUPA1|PING|...` line, and received the second `SUPA1|READY|LAB_SERIAL_ONLY` response. No watchdog was observed in this retry. No other protocol frame was sent.
- A separate serial-capture attempt initially returned no output because opening the adapter reset the target; a later capture with modem-control lines inactive confirmed boot and READY. This was an adapter/reset artifact, not a firmware result.

### NVS, table, and PHY observations

After the PING-only test, the NVS range `0x9000/0x6000` was read back privately and parsed with the ESP-IDF 5.5.2 NVS parser:

- 6 pages: all `Empty`.
- 756 entries: `Written=0`, `Erased=0`, `Empty=756`, `Invalid=0`.
- No non-empty NVS page or CRC failure was reported.

The post-test partition-table readback parsed successfully and still contains the three Lab-safe entries listed above. These observations describe only the read ranges and parser result; they do not prove erasure or absence of state elsewhere or in volatile driver memory.

During the first post-boot Wi-Fi driver initialization, firmware logs reported no NVS calibration data and a fallback calibration, then reported saving new RF calibration data. The earlier readback found that the `phy_init` partition changed after boot/calibration (private readback SHA-256 `f47a8ec3e9aff2318d896942282ad4fe37d6391c82914f54a5da8a37de1300c6`). This confirms that calibration/PHY state can be written despite the Lab-safe profile disabling Wi-Fi configuration NVS persistence. It must not be described as “no flash writes” or “no persistence.” The final PING-only retry itself did not involve Wi-Fi credentials.

## Stage status at the initial reprovisioning checkpoint

The rows below record the initial READY/PING-only run. The later follow-up section at the end of this report supersedes the initial-run status for Wi-Fi association, SYNC, key generation, and CSR capture.

| Stage | Status in initial run | Result |
|---|---|---|
| 1 — Backup, target, build/profile checks | **COMPLETED** | Backup hash and target checked; Lab-safe ESP-IDF 5.5.2 image validated. |
| 2 — Full 4 MiB flash erase | **COMPLETED** | Stub erase succeeded; no eFuse/security-state operation. |
| 3 — Write Lab-safe bootloader/table/app and verify | **COMPLETED** | First full layout installation verified; current app-only replacement independently verified. |
| 4.1 — Boot and READY | **COMPLETED** | `SUPA1|READY|LAB_SERIAL_ONLY` observed. |
| 4.2 — USB-UART PING handshake | **COMPLETED AFTER FIX** | Pre-fix attempt timed out/watchdogged; bounded post-fix CRC-valid PING received READY response. |
| 4.3 — Lab Wi-Fi association | **NOT PERFORMED IN INITIAL RUN** | No disposable isolated-lab credentials supplied privately. |
| 4.4 — Check credential persistence after Wi-Fi test | **NOT APPLICABLE / NOT PERFORMED IN INITIAL RUN** | No Wi-Fi credentials or association test; post-PING NVS parser was empty, but PHY calibration state was separately observed to change after boot. |
| 4.5 — SYNC time exchange | **NOT PERFORMED IN INITIAL RUN** | No Wi-Fi session or TIME frame. |
| 4.6 — On-device ECDSA P-256 key generation | **NOT PERFORMED IN INITIAL RUN** | No Wi-Fi/SYNC path reached. |
| 4.7 — CSR CN/URI SAN profile validation | **NOT PERFORMED IN INITIAL RUN** | No CSR generated. |
| 4.8 — Public CSR capture outside Git | **NOT PERFORMED IN INITIAL RUN** | No CSR file created. |
| 4.9 — Private-key non-export verification | **NOT PERFORMED IN INITIAL RUN** | No key generated; source-level intent is not physical proof. |
| 5 — Post-test NVS/table inspection | **PARTIAL** | Post-PING NVS and table readback parsed as described. No complete-flash or post-test PHY audit was performed. |

## Limits and follow-up

- The original read-only hardware inspection found a different pre-existing OTA partition layout and sensitive-name NVS indicators with opaque records. Those bytes were subsequently covered by the explicitly authorized full-chip erase; do not infer anything about their prior contents from the new table/NVS results.
- A clean NVS parse is not proof of driver-held credential-copy erasure, PHY/system persistence behavior, all-flash cleanliness, or physical secure erase. In this run the PHY calibration area was written after boot.
- The successful physical test is limited to Lab-safe boot, READY, and a single PING/READY exchange. No Wi-Fi, SYNC, key generation, CSR validation/capture, production-security/BLE Security 2/PoP, CA issuance, or MQTT mTLS test was performed.
- No production credentials or CA were used; eFuse/security state and `main` were not changed. PR #13 remains open, Draft, and unmerged.
- Module marking is unverified. Any next provisioning step requires disposable isolated-lab Wi-Fi credentials provided through the approved private mechanism and should remain within this Lab-safe profile. Do not treat this report as evidence of production readiness or driver/PHY erasure guarantees.


## Follow-up provisioning and CSR evidence (2026-12-08)

After the initial READY/PING-only checkpoint above, the Product Owner separately authorized a Lab-safe provisioning session using disposable isolated-lab Wi-Fi credentials. The following later results supersede the initial report's not-performed rows for Wi-Fi, SYNC, key generation, and CSR capture:

- Wi-Fi association completed on the isolated lab network.
- Operator-confirmed UTC SYNC completed; the device clock readback was within the documented tolerance.
- The device generated an ephemeral ECDSA P-256 private key locally and produced a public CSR; no private key was exported.
- The CSR was captured outside the repository at the operator-selected private path and independently validated: self-signature valid, CN `35a9291d-b405-40f7-b23d-0204fb0b0940`, P-256/secp256r1, ECDSA-SHA256, and exactly one matching URI SAN `urn:supa:device:35a9291d-b405-40f7-b23d-0204fb0b0940`.
- A later read-only inspection attempt could not synchronize with the ROM loader using `no-reset`. It stopped without resetting the board; therefore fresh post-provisioning NVS and PHY readbacks remain unavailable. The earlier six-empty-page NVS parse and PHY hash are pre-provisioning/PING-only evidence and must not be represented as post-provisioning state.

The later CSR and flash-inspection evidence is documented in [M5.2.1 post-provisioning read-only inspection](m5-2-1-post-provisioning-read-only-inspection.md). This follow-up does not authorize another reset, flash operation, CA request, certificate installation, or MQTT connection. No eFuse/security-state change occurred.
