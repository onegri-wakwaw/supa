# ESP32 Lab-safe Profile — M5.2.1 Phase A

**Status (2026-12-08):** the isolated USB-UART Lab-safe profile has been flashed and physically exercised on the authorized prototype. Boot/READY/PING, disposable lab Wi-Fi association, operator-confirmed UTC SYNC, on-device P-256 key/CSR generation, and offline CSR verification passed. Post-provisioning NVS/PHY readback is still unavailable. This is a Lab POC, not production security acceptance. See the [physical reprovisioning report](../milestones/m5-2-1-lab-safe-physical-reprovisioning.md), [post-provisioning inspection](../milestones/m5-2-1-post-provisioning-read-only-inspection.md), [consistency/security audit](../milestones/m5-2-1-lab-safe-consistency-audit.md), and [pre-flash review](../milestones/m5-2-1-preflash-safety-review.md).

## Profile boundary

| Profile | Purpose and transport | Security boundary |
|---|---|---|
| `lab-safe` | Disposable, isolated lab experiments over physical USB-UART; Wi-Fi credentials are hex-encoded inside bounded `SUPA1` frames. | CRC32 detects accidental corruption only. It is neither encryption nor authentication. UART payloads are observable/modifiable by anyone with access to the cable/pins. Use only an isolated lab network and disposable credentials. |
| `production-security` | Separate POC path using ESP-IDF Unified Provisioning over BLE with Security 2 and a unique per-device proof-of-possession/SRP password. | Remains distinct from Lab-safe. Its current encrypted-NVS and Flash Encryption configuration is not compatible with the recorded board eFuse state; this does not authorize changing those safeguards. |
| `ble-provisioning-lab` | Isolated BLE Security 2 validation path: same `network_provisioning` Security 2 code as production-security, with Flash Encryption, Secure Boot, and NVS encryption disabled so it can boot on a board whose eFuses are unburned. Uses SRP username `wifiprov` to match the reference client. | Lab-only. NVS holds the SRP salt/verifier and Wi-Fi credentials in plaintext; never use production PoP, production credentials, or enrolled device material with this profile. It validates the BLE/PoP implementation, not the production-security image. |

Neither software profile, by itself, is production enrollment, hardware security validation, or Product Owner approval to flash. ADR-019 remains Proposed and CA/operator production decisions remain open.

## Lab-safe implementation as inspected

The selected entry point is `firmware/m5_2_1_phase_a/main/app_main_lab_safe.c`. The Lab-safe defaults, partition table, and entry point are separate from the production-security profile. Its transport is **serial-only**: it does not start BLE, NimBLE, Protocomm, ESP-IDF Network Provisioning, or Security 2. Old sections in this document and in the Phase A milestone that describe Lab-safe BLE, `custom-data`, SRP verifier bootstrap, or BLE time exchange are superseded and are not descriptions of this implementation.

### UART and Wi-Fi credentials

- Frames are bounded `SUPA1|<body>|<CRC32>` ASCII lines. A harmless `PING` supports readiness checks. Parser limits and exact hex lengths are checked before accepting a Wi-Fi frame.
- Wi-Fi SSID and password bytes are represented as hexadecimal text in the frame. Hex is an encoding, not encryption; the credential is plaintext-equivalent to a serial observer who decodes it. CRC32 is unkeyed and does not stop a malicious party from constructing a valid frame.
- Treat physical USB-UART access as a trusted-operator boundary. Do not connect production devices, send production enrollment tokens/secrets, or use production Wi-Fi credentials. The network and all credentials must be disposable and isolated.
- The application requests `WIFI_STORAGE_RAM`, sets `wifi_init.nvs_enable = 0`, and the Lab-safe sdkconfig sets `CONFIG_ESP_WIFI_NVS_ENABLED=n`. The app source has no direct NVS API calls and zeroizes its application `wifi_config_t` copy after the Wi-Fi driver call. These are source/configuration facts; they do not prove runtime behavior or that every ESP-IDF component is incapable of flash persistence.
- PHY calibration/storage is a separate system-level concern. Do **not** claim “no flash writes” or “no NVS writes” across the whole runtime based only on the application entry point. Actual PHY persistence and flash behavior require target/runtime verification. The Lab-safe NVS partition is not a secret store.
- UART reads have a 120-second deadline with short polling intervals, bounded line length, and NUL rejection. While waiting for input, the application checks for a Wi-Fi-disconnect event. Invalid input zeroizes the application-owned line/body/config/CSR/key context before reporting a generic rejection and taking the controlled restart path; source-policy tests cover these properties but do not test runtime RAM or panic behavior.

### Time and device key/CSR

- After Wi-Fi connects, an operator supplies a bounded UTC value over another CRC32-framed serial message. It is applied to volatile system time only; source does not persist it. The laptop clock is operator-trusted, not cryptographically attested.
- After time acceptance, firmware creates a random session UUID and P-256 key in RAM; it constructs and verifies a CSR (UUID CN, one `urn:supa:device:<UUID>` URI SAN, ECDSA-SHA256). Only the public CSR is printed on UART. Source does not serialize or export the private key.
- The UUID and key are ephemeral to this boot. The private key is temporary RAM state and remains resident while CSR-ready; the controlled failure/restart and ESP-IDF shutdown-handler paths attempt application key cleanup. After `CSR_READY`, firmware accepts one `END|<SHA-256 of exact CSR DER>` frame, bound to that session's CSR, with a 120-second deadline. It then attempts teardown and emits `SESSION_ENDED` only if teardown calls report success before restarting. Timeout, disconnect, invalid input, or cleanup errors take a failure/restart path. The helper sends END after storing the public CSR and reports session completion only after `SESSION_ENDED`. This is bounded best-effort session termination, not a forensic zeroization guarantee. There is no demonstrated on-silicon zeroization or physical memory inspection. Source-level teardown unregisters owned event-handler instances, requests disconnect/stop, switches to RAM storage and submits an empty STA config before Wi-Fi deinit, then destroys the default STA netif and event resources when safe. These are best-effort API calls: failure is logged and may leave resources uncleared until reset. Do not infer that application cleanup erases driver/internal credential copies, PHY calibration state, or other system-owned data. Fresh post-provisioning NVS/PHY reads remain unavailable because the no-reset ROM synchronization attempt failed and no reset was authorized. The historical PING-only empty-NVS result is pre-provisioning evidence only; RF calibration writes to phy_init were observed during Wi-Fi initialization.
- The host script `tools/send_lab_wifi.py` uses USB-UART and prompts for the SSID and `SYNC` confirmation. It reads the password directly from a controlling `/dev/tty` with terminal echo disabled; it fails closed if no controlling TTY is available. Do not pass passwords through command-line arguments, environment variables, shell history, chat, or GitHub. Enter only disposable isolated-lab credentials. The helper validates the firmware's byte-length constraints and UTF-8, builds the hex frame in mutable buffers, and best-effort overwrites application-owned mutable buffers after use or error. Python, the terminal, OS, pyserial, UART driver, firmware RAM/driver, and PHY/system state may retain copies; this is not secure zeroization and CRC32/hex are neither encryption nor authentication. Host source/tests do not prove that a board accepted the payload.
- The documented Lab-safe Wi-Fi/SYNC/CSR command has already been exercised under the Product Owner's explicit authorization on the disposable prototype. Any repeat physical session, reset, flash read, or other hardware operation still requires scope-specific authorization. For a separately authorized repeat, install pinned pyserial==3.5 and run from firmware/m5_2_1_phase_a: python tools/send_lab_wifi.py --port <USB-UART-device> --device-id <registered-device-uuid> --csr-output <new-path-outside-repository>. The helper sends the canonical Registry UUID before accepting Wi-Fi credentials; firmware uses that value for the CSR CN and URI SAN. The UUID is an identity selector, not an authenticator: USB-UART remains the physical trust boundary, and the helper waits for READY and hides the password prompt. Only the registered disposable Lab device and isolated-lab credentials are permitted.
- Lab-safe stops at a public CSR. There is no CA issuance, certificate installation, Registry enrollment, or MQTT mTLS. Physical production BLE Security 2/PoP is separate and remains unvalidated by this Lab-safe path.

## Production-security provisioning stays separate

The production-security POC retains its distinct BLE ESP-IDF Unified Provisioning Security 2 path and per-device unique proof-of-possession/SRP password. Do not move production credentials or security behavior into the Lab-safe UART workflow, and do not infer that Lab-safe uses BLE Security 2 or PoP. Production Security 2 interoperability and wrong-PoP rejection are separate hardware acceptance tests; they have not been established by this software audit.

The `production-security` project defaults require Flash Encryption to already be enabled and configure encrypted NVS/key protection. The recorded board had Flash Encryption and Secure Boot disabled. Do not remove the bootloader guard, burn eFuses, or flash the production-security profile to work around that mismatch. The separate Lab-safe build configuration does not establish that baseline flash/NVS data is safe to overwrite.

## Build and evidence

Build only the explicitly selected profile, with the pinned ESP-IDF 5.5.2 container/toolchain. These commands compile; they do not contact or write to hardware:

```bash
cd firmware/m5_2_1_phase_a
python tools/build_profile.py --profile production-security build
python tools/check_bootloader_margin.py \
  --build-dir build/production-security \
  --sdkconfig build/production-security/sdkconfig \
  --partition-csv partitions.csv

python tools/build_profile.py --profile lab-safe build
python tools/check_bootloader_margin.py \
  --build-dir build/lab-safe \
  --sdkconfig build/lab-safe/sdkconfig \
  --partition-csv profiles/lab-safe/partitions.csv

python tools/build_profile.py --profile ble-provisioning-lab build
python tools/check_bootloader_margin.py \
  --build-dir build/ble-provisioning-lab \
  --sdkconfig build/ble-provisioning-lab/sdkconfig \
  --partition-csv profiles/ble-provisioning-lab/partitions.csv
```

The build wrapper rejects flash, erase, and eFuse write subcommands, validates each profile independently, and uses separate build directories. Preserve bootloader minimum headroom `0x100`; never lower the guard to make a profile pass. Previously recorded CI #573 measurements were production-security bootloader `0x6ef0` (limit `0x7000`, headroom `0x110`) and app `0x103600` (factory `0x200000`); Lab-safe bootloader `0x66c0` (headroom `0x940`) and app `0xfd9b0` (factory `0x200000`). These are historical build artifacts, not measurements from the current local revalidation; see the linked audit for freshly observed results and test boundaries.

Host-side source/parser/client tests can establish software properties only. They cannot establish serial confidentiality, Wi-Fi connection, NVS/PHY persistence, CSR generation on silicon, reboot cleanup, API cleanup success, or any other physical behavior.

## Physical safety gate and pending tests

**Historical gate status:** the earlier pre-flash NO-GO was superseded by subsequent Product Owner authorization after the persistent backup was verified and the Lab-safe layout was installed. The full-flash erase and Lab-safe installation are historical completed actions, not permission for further writes. The current board is a disposable Lab prototype; the production-security profile remains blocked by its Flash Encryption precondition. Do not read/write flash/NVS/eFuses, erase, flash, or change eFuses again without separate explicit authorization.

Before proposing a separate Product Owner flash-approval request:

1. Operator identifies the absolute path of the persistent secure backup outside the repository; verify exact 4 MiB size and recorded SHA-256 without opening/copying it into the repository.
2. After the backup gate passes, independently plan an authorized **read-only** flash inspection: identify the actual partition table/firmware version and inspect NVS with a compatible NVS parser. Unknown or undecryptable contents are not “clean”; if safe inspection cannot be done, use a different board with a provably clean baseline.
3. Review the pinned ESP-IDF PHY/NVS writers and runtime logging/error/teardown behavior. Plan controlled UART access and disposable credentials/network; do not treat source-level teardown as proof of hardware cleanup.
4. Complete software builds, profile validation, host tests and size guards on the intended commit. Review the exact Lab-safe image/partition offsets and restore plan.
5. Only then request explicit Product Owner approval for that specific Lab-safe image. Flashing approval is separate; this document grants none.

Still unproven: comprehensive credential persistence/erasure, post-provisioning NVS/PHY state, all error/reboot paths on silicon, forensic zeroization, and production BLE Security 2/PoP interoperability. CA issuance from the ESP32-produced CSR, certificate installation, Registry activation, and MQTT mTLS remain unperformed.
