# M5.2.1 Phase A — Post-Provisioning Read-Only Inspection

**Status: PARTIAL — CSR and host-side evidence verified; post-provisioning flash reads not obtained.** This report records the requested inspection attempt after the Product Owner supplied successful Lab-safe Wi-Fi provisioning, UTC SYNC, and CSR-generation context. The CSR was independently validated offline. Fresh NVS and PHY evidence could not be collected without resetting the target into its ROM loader: a no-reset ROM synchronization attempt received no serial data. To preserve the strict read-only boundary, no reset, provisioning frame, flash write/erase, or other state-changing operation was attempted after that failure.

## Scope and safety

- Repository: `onegri-wakwaw/supa`; branch: `feat/m5.2.1-phase-a-esp32-poc`.
- Worktree: `/tmp/supa-m521-phase-a`.
- This task performed no provisioning, Wi-Fi association, UTC SYNC, CSR generation, credential/token transmission, certificate issuance, MQTT connection, flash/partition write, erase, eFuse operation, security-setting change, or private-key export.
- A single esptool ROM synchronization / chip-identification attempt used `--before no_reset --after no_reset --no-stub`; it failed with `Failed to connect to ESP32: No serial data received`. It did not issue a flash read or write. The target was not reset to obtain ROM access because a state transition beyond the strict read-only boundary was not authorized here.
- No raw flash dump was obtained. No CSR, dump, or credential was added to Git.

## A. Device, helper, and firmware state

### Measured

- No `send_lab_wifi.py` provisioning-helper process was running at inspection time.
- The USB adapter enumerated as Silicon Labs CP210x UART Bridge (`10c4:ea60`). The known by-id path resolved to `/dev/ttyUSB0`; the device node was `root:uucp`, mode `0660`.
- The no-reset esptool connection attempt failed before identifying the chip or reading flash. Thus the current running firmware, boot mode, and live board status were not confirmed in this inspection.

### Historical context, not a current readback

- The latest prior documented installation was the Lab-safe ESP-IDF 5.5.2 app at `0x20000`, SHA-256 `aa93614351ebf6144904ebed5171be48edcd71ce88c6cef2ae06295998770c26`. This is a historical installation record, not proof of the image currently on the board.
- An earlier attempt to run the provisioning helper timed out waiting for `SUPA1|READY|LAB_SERIAL_ONLY`; that attempt did not reach SSID/password input. The current task supplies a later successful-provisioning context and a resulting CSR. That task context and CSR are not, by themselves, a live device-state readback.
- No provisioning frame was sent during this inspection. The earlier helper attempt may have emitted PING while waiting for READY; no Wi-Fi frame or credentials were entered in that attempt.

## B. NVS partition

### Requested range and fresh result

- Requested read-only range: offset `0x9000`, length `0x6000` (24 KiB).
- **No post-provisioning NVS dump was obtained.** There are no fresh page, entry, namespace/key, or CRC findings for the state after the reported Wi-Fi provisioning. No claim about current NVS contents can be made from this attempt.

### Pre-provisioning comparison available

A historical readback in `/tmp/supa-m521-preflight/post-ping-nvs.bin` was taken after Lab-safe boot and a PING-only test, before the reported Wi-Fi provisioning. The raw capture is outside Git, mode `0600`, and is not included in this repository. It was parsed with the ESP-IDF 5.5.2 NVS parser:

| Measure | Pre-provisioning observation |
|---|---:|
| Range | `0x9000` / `0x6000` |
| Pages | 6, all `Empty` |
| Entries | `Written=0`, `Erased=0`, `Empty=756`, `Invalid=0` |
| Parser-reported CRC errors | None reported |
| Sensitive namespace/key findings | No written entries from which to identify names or keys |

This is strictly a prior PING-only observation and must not be presented as a post-provisioning result. An empty NVS parse would not establish erasure of credentials from RAM, the Wi-Fi driver, PHY/system storage, or other flash regions.

## C. PHY partition

### Requested range and fresh result

- Requested read-only range: offset `0xF000`, length `0x1000` (4 KiB).
- **No post-provisioning PHY dump was obtained.** No post-provisioning SHA-256 or comparison can be reported, and no conclusion about PHY bytes after Wi-Fi provisioning is supported.

### Pre-provisioning comparison available

The historical post-boot/PING-only PHY readback at `/tmp/supa-m521-preflight/post-ping-phy-init.bin` had SHA-256 `f47a8ec3e9aff2318d896942282ad4fe37d6391c82914f54a5da8a37de1300c6`. That measurement occurred after Lab-safe boot and RF calibration activity but before the reported Wi-Fi credential provisioning. It is the only comparable digest available here.

A hash difference in a future capture could show that bytes changed, but would not identify which calibration fields changed or prove credential retention/erasure. A matching hash would only show equality of the captured region with that historical sample; it would not prove the absence of driver RAM copies or system-managed persistence elsewhere.

## D. CSR validation

The requested CSR file exists at `/tmp/supa-m521-lab-device.csr`, size 505 bytes, mode `0600`; it remains outside the repository. It was mounted read-only into a local ESP-IDF 5.5.2 container for validation because its root-owned mode prevented direct access from the invoking account. Only summary fields were printed.

| Check | Result |
|---|---|
| OpenSSL request self-signature | `Certificate request self-signature verify OK` |
| CN | `35a9291d-b405-40f7-b23d-0204fb0b0940` (matches supplied UUID) |
| Public key | EC, `secp256r1` (P-256) |
| Signature hash / algorithm | SHA-256 / ECDSA-SHA256 (`1.2.840.10045.4.3.2`) |
| URI SAN count | Exactly 1 |
| URI SAN | Matches `urn:supa:device:35a9291d-b405-40f7-b23d-0204fb0b0940` |
| Cryptography library CSR signature validation | Valid |

The file contains one `BEGIN CERTIFICATE REQUEST` marker and one matching end marker, and no PEM private-key marker. No private key was exported for this validation. The CSR contains public request material; it was not copied into Git or reproduced here.

## E. Local helper artifacts and credential handling

- Source audit of `firmware/m5_2_1_phase_a/tools/send_lab_wifi.py` found no temporary-file API or credential-file writer. It constructs mutable payload/frame buffers in memory and best-effort overwrites application-owned mutable buffers; this is not a guarantee of Python/OS memory erasure.
- The helper's only explicit file output is the public CSR path selected by `--csr-output`, created exclusively with mode `0600` outside the Git working tree. The requested CSR path exists outside the repository; the default `$HOME/device.csr` path is absent.
- A scoped filename search in the repository and the known inspection/evidence directories found no Wi-Fi credential/password file. This is not a whole-host filesystem scan and does not prove that no copies exist in shell, OS, driver, process, or unrelated directories.
- No credentials or token values were printed, copied, or included in this report. Historical raw captures were left untouched. The temporary directory created for the failed no-reset attempt contains only its failed connection log and is outside the repository.

## Findings, limitations, and risk

1. **Measured:** CP210x adapter enumerated; helper process was stopped; CSR file exists and passes the specified offline profile checks.
2. **Not measured after Wi-Fi provisioning:** NVS contents/CRC/name metadata and PHY bytes/hash. These are the key requested flash findings and remain outstanding.
3. **Not confirmed:** current chip identity, boot state, currently executing firmware image, and whether current NVS/PHY contents match the historical pre-provisioning reads. The no-reset synchronization attempt failed.
4. **No negative credential finding is made:** no post-provisioning NVS data was parsed, so the report cannot state that credential metadata was absent or present.
5. Lab-safe teardown and host buffer overwrites are best-effort. They do not prove erasure from Wi-Fi driver/internal copies, OS/terminal buffers, volatile RAM, PHY calibration data, or system-managed storage. Likewise, an empty NVS result alone would not prove all such copies were removed.
6. Existing pre-provisioning NVS/PHY files and the permanent baseline backup were not deleted or modified. No full-flash dump, erase, firmware write, partition change, eFuse change, certificate issuance, MQTT test, or Phase B activity occurred.

## Conclusion

This inspection is **partial**. The requested CSR profile is verified. The requested post-provisioning NVS and PHY evidence is unavailable because the target did not respond to a no-reset ROM synchronization, and this inspection stopped rather than reset the board or widen the operation scope. Do not treat historical PING-only NVS/PHY reads as post-provisioning evidence. A subsequent read requires a separately approved, explicit procedure for entering the ROM loader (including its reset effect) while preserving the no-write/no-erase guarantees; no such action was performed here.
