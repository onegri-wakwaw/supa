# M5.2.1 — Lab-safe Physical Reprovisioning

**Status: BLOCKED before erase/write.** Read-only preflight completed, but this operation did **not** erase or write flash, install firmware, or execute firmware. Physical test steps remain not performed. The board remains in the ROM bootloader after read-only identification. This is not a GO decision or authorization to continue.

## Stop reason

The request contains a direct conflict: the absolute boundary says **“Jangan menjalankan firmware apa pun”**, while Stage 4 requires booting and exercising Lab-safe firmware (READY/PING, Wi-Fi, SYNC, key generation, and CSR). I stopped before destructive steps rather than interpreting that boundary. In addition, no disposable isolated-lab Wi-Fi credentials were supplied through a private channel; no credentials were requested in this run.

To continue, the Product Owner must clarify explicitly whether the “do not run firmware” constraint is lifted for the specified Lab-safe image and staged test only, while retaining the prohibition on production firmware, production credentials, eFuse/security-state changes, CA issuance, and MQTT mTLS. The operator must also provide disposable lab Wi-Fi credentials through the approved private-secret interaction. If the prohibition remains, no device firmware test can proceed.

## Repository and scope

- Repository: `onegri-wakwaw/supa`.
- Branch: `feat/m5.2.1-phase-a-esp32-poc`.
- Source HEAD at preflight: `b58b3fdcae716e031a6663cdee360932d2274b3d`.
- Only this report is added by this checkpoint; firmware and configuration source were not edited.
- No eFuse, Flash Encryption, Secure Boot, NVS reset/erase, or production-security operation was performed.
- No CA issuance or MQTT mTLS test was performed.

## Stage 1 — Read-only preflight results

### Backup

The persistent operator-designated backup was checked again before any device write:

| Property | Result |
|---|---|
| Path | `/mnt/data/Dataku/Coding/backup/esp32-baseline.bin` |
| Size | `4,194,304` bytes (4 MiB) |
| SHA-256 | `5c445340104288e93616845e69bc3d499c515c5b489da45ad168af08b2526d8d` |
| Reference match | Yes |
| Mode | `0600` |

The backup was not overwritten, moved, content-inspected, or added to Git.

### Device identity and port

The operator-provided by-id path resolved to `/dev/ttyUSB0`; the device node was group `uucp`. Read-only esptool identification was repeated using the ROM bootloader:

- Chip: ESP32-D0WD-V3, revision 3.1.
- Crystal: 40 MHz.
- Flash: detected as 4 MiB, 3.3 V.
- No MAC address is reproduced in this report.

The commands used `--chip esp32`, the supplied `/dev/serial/by-id/...0001-if00-port0` path, `--before no-reset`, `--after no-reset`, `--no-stub`, and one connection attempt for `chip-id` and `flash-id`. Both succeeded. No flash write, erase, `run`, or eFuse write command was issued.

### Build and profile provenance

Because the existing Lab-safe app binary was newer than the existing flash-argument metadata, I did not use that stale artifact set. I performed a clean Lab-safe-only build with `espressif/idf:v5.5.2` using `python tools/build_profile.py --profile lab-safe fullclean build`. Build and profile validation succeeded.

Generated configuration validation confirmed:

- `CONFIG_SUPA_PROFILE_LAB_SAFE=y` and `CONFIG_IDF_TARGET="esp32"`.
- Flash size `4MB`; partition-table offset `0x8000`.
- Flash Encryption, its require-already-enabled setting, Secure Boot V2, NVS encryption/key protection, Wi-Fi NVS persistence, and NimBLE NVS persistence are disabled in generated Lab-safe configuration.
- Lab-safe application source is selected (`app_main_lab_safe.c`).
- No device security state was changed.

The official ESP-IDF 5.5.2 partition-table parser verified the generated Lab-safe table:

| Name | Type/subtype | Offset | Size |
|---|---|---:|---:|
| `nvs` | data/nvs | `0x9000` | `0x6000` (24 KiB) |
| `phy_init` | data/phy | `0xf000` | `0x1000` (4 KiB) |
| `factory` | app/factory | `0x20000` | `0x200000` (2 MiB) |

Build-generated flash settings and offsets (inspected only; **not executed**) are DIO, 40 MHz, 4 MiB; bootloader at `0x1000`, partition table at `0x8000`, and Lab-safe app at `0x20000`. All three image ranges end below `0x400000`. `image_info` accepted the bootloader and app images. Bootloader size is `0x66c0` with `0x940` headroom against the `0x7000` limit; app size is `0xb93a0`, leaving `0x146c60` in the factory partition.

Artifact SHA-256 values:

| Artifact | Size | SHA-256 |
|---|---:|---|
| Lab-safe bootloader | `0x66c0` bytes | `75516962b7e6d76746aa8711a052e19db154d0291d90718dfdae63b9432c1dbf` |
| Lab-safe partition table | `0xc00` bytes | `0ca8ffd7c71d32606a947b13d6f630bc790a7844a71e705e6d2ad3ae2ade8a68` |
| Lab-safe app | `0xb93a0` bytes | `01ce6c18e737f87504b171f6a9b44a1efaa0de23be626011f19a4613a2cb545a` |

A limited plaintext pattern scan found no matches for common private-key PEM, certificate PEM, access-token, and credential-assignment patterns in these artifacts. This is not a complete semantic secret audit; no production credential or tenant secret was supplied to the build.

### Preflight log

Sanitized preflight/build logs were saved outside the repository in `/tmp/supa-m521-preflight/` with private directory permissions. No raw flash/NVS dump or backup was included in those logs or this report.

## Stages 2–6

| Stage | Status | Result |
|---|---|---|
| 2 — Full 4 MiB flash erase | **NOT PERFORMED** | Stopped before erase due to the instruction conflict. |
| 3 — Write Lab-safe bootloader/table/app and read-back verification | **NOT PERFORMED** | No write operation or post-write read occurred. |
| 4.1 — Boot and `SUPA1|READY|LAB_SERIAL_ONLY` | **NOT PERFORMED** | Firmware was not run. |
| 4.2 — USB-UART PING handshake | **NOT PERFORMED** | Firmware was not run. |
| 4.3 — Lab Wi-Fi association | **NOT PERFORMED** | No disposable lab credentials were provided; firmware was not run. |
| 4.4 — Verify no Wi-Fi credential persistence | **NOT PERFORMED** | No new NVS readback was performed after a test; no test took place. |
| 4.5 — SYNC time exchange | **NOT PERFORMED** | Firmware was not run. |
| 4.6 — On-device ECDSA P-256 key generation | **NOT PERFORMED** | Firmware was not run. |
| 4.7 — CSR CN/URI SAN profile validation | **NOT PERFORMED** | No device CSR was generated or captured. |
| 4.8 — Public CSR capture outside Git | **NOT PERFORMED** | No CSR output file was created. |
| 4.9 — Private-key non-export verification | **NOT PERFORMED** | No device test took place; source-level intent is not physical proof. |
| 5 — Post-test NVS/table inspection | **NOT PERFORMED** | No reprovisioning or test occurred. The prior read-only inspection found sensitive-name NVS indicators and opaque records; that pre-erase state must not be mistaken for a post-test result. |

## Limitations and next action

- No erase/install/physical provisioning has occurred. The preflight proves only backup integrity, current read-only device identity, and local Lab-safe build/artifact properties.
- The prior hardware report found the board's old actual partition layout differed from the POC and NVS contained active sensitive-name indicators plus opaque records. This checkpoint has not changed or re-evaluated that on-device state.
- PHY/system persistence and driver-held credential copies are not established by this preflight; a successful API call or clean NVS parse would not prove secure erasure.
- A visual ESP32-WROOM-32U module-marking check remains unconfirmed.
- Do not interpret this report as permission to erase, flash, boot, or test. Resolve the firmware-execution conflict first. If continuation is authorized, re-run the backup and target checks immediately before device writes, record the exact destructive/read-back commands, use only disposable isolated-lab credentials supplied privately, and stop if any target/image mismatch occurs. Keep eFuse/security state unchanged. Do not proceed to CA issuance or MQTT mTLS.
