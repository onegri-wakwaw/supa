# M5.2.1 Physical Safety Gate — Read-only Hardware Inspection

**Status: NO-GO for Lab-safe firmware testing/flashing.** This report records a read-only inspection performed against the previously identified ESP32 board. The actual flash partition table differs from both repository POC tables, and parsed NVS contains active entries with metadata associated with Wi-Fi configuration, an SSID/network name, authentication/token data, and device identity. Some variable-length records remain opaque. No data was erased or changed, and this report does not authorize flashing or firmware execution.

## Scope and safety boundary

- Repository: `onegri-wakwaw/supa`; branch: `feat/m5.2.1-phase-a-esp32-poc`.
- Repository head before this report: `ec71c05e19c9e87b8df46588e4849609f39d0624`.
- Backup source was the operator-designated persistent copy at `/mnt/data/Dataku/Coding/backup/esp32-baseline.bin`.
- Hardware access was limited to ROM bootloader chip/flash identification and read-only flash/eFuse reads. The initial chip identification used esptool's default reset-to-ROM-bootloader behavior; subsequent read commands used `--before no-reset --after no-reset --no-stub`. The device remained in the ROM bootloader; the application was not run.
- No flash/eFuse write, erase, NVS reset, configuration change, encryption-state change, Secure Boot operation, or firmware execution was performed. No raw NVS or eFuse dump is included in this repository or uploaded to GitHub.
- Temporary raw captures and the raw eFuse summary were kept outside the repository in a private temporary directory. They may contain sensitive bytes/identifiers and are not reproduced here.

## A. Persistent backup verification

| Property | Result |
|---|---|
| Path | `/mnt/data/Dataku/Coding/backup/esp32-baseline.bin` |
| Size | `4,194,304` bytes (exactly 4 MiB) |
| SHA-256 | `5c445340104288e93616845e69bc3d499c515c5b489da45ad168af08b2526d8d` |
| Product Owner reference | Exact match |
| File mode observed | `0600` |

The backup was only stat'ed and hashed; it was not moved, modified, opened for content inspection, or added to Git.

## B. Repository layout and persistence audit

The POC build uses partition-table offset `0x8000` and declares a 4 MiB ESP32 target. The two source layouts differ from one another as follows:

### `production-security` source table (`firmware/m5_2_1_phase_a/partitions.csv`)

| Name | Type/subtype | Offset | Size | Flags |
|---|---|---:|---:|---|
| `nvs` | data/nvs | `0x9000` | `0x6000` | — |
| `nvs_keys` | data/nvs_keys | `0xf000` | `0x1000` | `encrypted` |
| `phy_init` | data/phy | `0x10000` | `0x1000` | — |
| `factory` | app/factory | `0x20000` | `2 MiB` | — |

Production-security sdkconfig defaults enable NVS encryption, protect NVS keys using Flash Encryption, enable Wi-Fi NVS support, and require Flash Encryption to already be enabled. Its application source calls NVS APIs and stores device PKI/bootstrap material; this is a source-level indication of possible historical data categories, not proof that this profile was installed or run on this board.

### `lab-safe` source table (`firmware/m5_2_1_phase_a/profiles/lab-safe/partitions.csv`)

| Name | Type/subtype | Offset | Size | Flags |
|---|---|---:|---:|---|
| `nvs` | data/nvs | `0x9000` | `0x6000` | — |
| `phy_init` | data/phy | `0xf000` | `0x1000` | — |
| `factory` | app/factory | `0x20000` | `2 MiB` | — |

Lab-safe disables NVS encryption, Flash Encryption, Secure Boot V2, NimBLE NVS persistence, and `CONFIG_ESP_WIFI_NVS_ENABLED`; its application sets `wifi_init.nvs_enable = 0`, uses `WIFI_STORAGE_RAM`, and does not call application NVS APIs. These settings do not demonstrate that PHY/system components never persist calibration or other state, nor do they prove that Wi-Fi driver-held credentials are securely erased.

## C. Read-only device inspection

### Identity and capacity

| Property | Read-only finding |
|---|---|
| Chip | ESP32-D0WD-V3 |
| Revision | 3.1 |
| Crystal | 40 MHz |
| SPI flash | Detected as 4 MiB, 3.3 V |
| USB-UART path | Operator-provided CP210x `/dev/serial/by-id/...0001-if00-port0` path resolved to `/dev/ttyUSB0` |
| Module marking | **Not visually verified**; ESP32-WROOM-32U remains unconfirmed |

The esptool chip identification output left the board in the bootloader. No MAC address is reproduced in this report.

### eFuse findings (read-only)

`espefuse` summary completed successfully in read-only mode. Only security-relevant scalar fields are reported; raw block content, MAC, and identifiers are omitted.

| Field | Observed value |
|---|---|
| `FLASH_CRYPT_CNT` | `0` — Flash Encryption not enabled |
| `FLASH_CRYPT_CONFIG` | `0` |
| `ABS_DONE_0`, `ABS_DONE_1` | `false` — Secure Boot not enabled |
| `JTAG_DISABLE` | `false` |
| `UART_DOWNLOAD_DIS` | `false` |
| `DISABLE_DL_ENCRYPT`, `DISABLE_DL_DECRYPT` | `false` |
| `CODING_SCHEME` | `NONE` |
| `KEY_STATUS` | `false` |
| `RD_DIS`, `WR_DIS` | `0` |
| Readable key blocks | Reported readable and all-zero by the read-only summary; no raw values are included |

No eFuse was burned, protected, or otherwise changed. These observations describe the fields readable through this tool/read path; they are not a general certification of every hardware security property.

### Actual partition table read from flash

The partition-table sector was read with esptool 5.7.0 using `read-flash 0x8000 0x1000 <private-temp-file>`, then parsed offline using the ESP-IDF 5.5.2 partition-table parser. The parser verified the table. The actual table is:

| Name | Type/subtype | Offset | Size | Flags |
|---|---|---:|---:|---|
| `nvs` | data/nvs | `0x9000` | `20 KiB` (`0x5000`) | — |
| `otadata` | data/ota | `0xe000` | `8 KiB` (`0x2000`) | — |
| `app0` | app/ota_0 | `0x10000` | `1280 KiB` (`0x140000`) | — |
| `app1` | app/ota_1 | `0x150000` | `1280 KiB` (`0x140000`) | — |
| `spiffs` | data/spiffs | `0x290000` | `1408 KiB` (`0x160000`) | — |
| `coredump` | data/coredump | `0x3f0000` | `64 KiB` (`0x10000`) | — |

There is no `nvs_keys` or dedicated `phy_init` partition in this actual table. The NVS partition occupies `0x9000–0xdfff`; OTA metadata begins at `0xe000`; OTA app slot `app0` begins at `0x10000`. This is not the repository `production-security` or `lab-safe` table. Notably, addresses assigned to NVS/keys/PHY/factory by the POC layouts overlap actual OTA metadata/app regions, or vice versa. Therefore **do not use POC offsets to interpret this device's flash** and do not assume the previous firmware/profile or app contents from the repository table.

## D. NVS inspection methodology and sanitized findings

### Method

1. Read the actual table sector first and parse it with the ESP-IDF 5.5.2 tool; used the discovered NVS range, not repository-assumed offsets.
2. With esptool 5.7.0, read exactly `0x5000` bytes from actual NVS offset `0x9000` using `read-flash 0x9000 0x5000 <private-temp-file>`, `--no-stub`, and `--before no-reset --after no-reset`. The result was kept as a mode-`0600` temporary file outside the repository.
3. Parsed the dump offline using ESP-IDF 5.5.2's NVS parser (`nvs_parser.py`). An aggregate-only script counted page states, CRC outcomes, entry types, and semantic name categories. It did not print or persist namespace/key strings or any values in the report. No NVS decryption, key recovery, or device-side decode was attempted.
4. The actual table contains no NVS key partition and the eFuse read shows Flash Encryption disabled. The observed NVS metadata was parseable directly. This does not exclude application-level encrypted/opaque payloads or data outside the NVS partition.

### Findings (redacted)

- The 20 KiB partition parsed as five NVS pages: one `Active`, two `Full`, and two `Empty`.
- The parser found 36 entries marked `Written` and 45 entries marked `Erased`. Page/header, entry, and variable-data CRC checks reported no failures for parsed entries.
- Active entry metadata includes fields semantically associated with Wi-Fi/station configuration and an SSID/network name, plus an authentication/token-labelled field and device-identity-labelled data. This is a **sensitive-residue indicator**. Values and raw names are intentionally not reproduced, and this inspection does not establish whether the fields represent currently valid credentials or which firmware created them.
- The NVS contains variable-length string/blob records; some are associated by metadata with sensitive categories and at least one logical record has no reliable semantic classification. Their contents were not decoded or printed. Unknown/opaque records remain **unknown**, not clean.
- The 45 entries marked `Erased` are logical NVS entry states, not proof that underlying flash bytes have been securely erased. No erase or reset was attempted.
- No claim is made that NVS parsing identifies all data elsewhere in flash, app partitions, coredump, OTA metadata, PHY/system storage, driver RAM, or eFuse-protected content.

## E. Comparison, limitations, and decision

### Comparison with POC

The actual table is an OTA layout (`otadata`, `app0`, `app1`, SPIFFS, coredump), while both current POC profiles declare a single `factory` application and a dedicated PHY partition; production-security additionally declares `nvs_keys`. The NVS size differs (`0x5000` actual versus `0x6000` in each POC table). The old firmware/profile that produced the observed table and NVS state is unknown. A source build or repository partition CSV is not evidence that the same image/table is on the physical board.

### Limitations

- The module package marking could not be visually confirmed; ESP32-WROOM-32U identity is unverified.
- NVS entries with sensitive semantic names and opaque records cannot be declared safe or clean. Values were deliberately not disclosed; no validity check against a live network/service was made.
- Flash bytes outside actual NVS were not parsed for application-level secrets. The full backup was hashed but not inspected.
- This read does not prove all PHY/system persistence, hardware driver-held copies, volatile RAM contents, or physical erasure behavior. PHY behavior remains unverified; there is no dedicated PHY partition in the actual table, but components may have other persistence behavior.
- eFuse findings are a read-only summary, not exhaustive hardware-security certification.
- No firmware was executed and no runtime behavior was tested.

### Recommendation: **NO-GO**

Do not flash or test the Lab-safe image on this board based on this inspection. The actual partition table is incompatible with both current POC layouts, active NVS metadata indicates potentially sensitive Wi-Fi/authentication/identity residue, and opaque data remains unclassified. Preserve the backup and device state. Do not erase/reset NVS or flash to resolve the findings. Any future proposal requires a separately reviewed plan for this exact actual layout and unknown prior firmware, risk assessment of the identified and opaque residue, and separate explicit Product Owner authorization for a specific image. This report does not itself grant that authorization.
