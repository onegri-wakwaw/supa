# M5.2.1-A1 Lab-safe Session Termination

**Status (2026-12-07):** software-only implementation completed on `feat/m5.2.1-phase-a-esp32-poc`. No physical ESP32 action was performed for A1. PR #13 remains open, Draft, and unmerged; this report grants no hardware authorization.

## Scope and behavior

After `CSR_READY`, firmware accepts one `END|<lowercase SHA-256>` USB-UART frame bound to the DER bytes decoded from that session's public CSR PEM. This close request contains no private material. Firmware uses a 120-second session deadline; timeout, Wi-Fi disconnect, malformed/mismatched frame, or teardown error takes the failure/cleanup/restart path. On a valid END, it clears application-owned state, runs the existing ordered Wi-Fi teardown, and emits `SESSION_ENDED` only when cleanup APIs report success, then restarts.

The host helper stores the public CSR at the operator-selected exclusive path, waits for `CSR_READY`, computes and sends the DER digest frame, then waits for `SESSION_ENDED`. It surfaces readiness/cleanup timeout and disconnect/failure status. A successful status means only that the firmware cleanup API path reported success; it is not evidence of forensic erasure.

The existing teardown order remains unchanged: clear application buffers; disconnect and wait; while Wi-Fi/interface remains available set RAM storage and submit an empty STA config; only then stop Wi-Fi, release owned handlers and dependent resources. Temporary host/firmware buffers (including UART byte, time payload/structures, entropy/DRBG state, and CSR digest) receive best-effort zeroization where application-owned. This is not a guarantee about Python, UART/OS, driver, Wi-Fi stack, RAM, PHY/system persistence, or every device copy.

## Security and evidence boundaries

- Lab-safe transport remains physical USB-UART only. Hex encoding and CRC32 are not encryption or authentication. Use only disposable credentials and an isolated lab network.
- The private key is temporary RAM state and remains resident while CSR-ready. The cleanup path best-effort shortens its lifetime; no forensic zeroization claim is made.
- A prior read-only ROM synchronization attempt for post-provisioning inspection failed without resetting the target, and reset was not authorized. Fresh post-provisioning NVS and PHY readbacks are unavailable; historical empty-NVS observations are not current measurements. Empty NVS would not prove copies are absent from RAM, drivers, PHY/system state, or all flash.
- Physical production BLE Security 2/PoP is separate and remains unvalidated here. This task does not include CA issuance, certificate installation, Registry enrollment, or MQTT mTLS.
- No physical target, serial port, flash, NVS, or eFuse was accessed for A1. Build/test success is software evidence only.

## Validation

Final local software validation used ESP-IDF **5.5.2**. Both profile builds, profile validators, and bootloader margin guards passed. The minimum guard remains `0x100`:

| Profile | Bootloader | Limit | Headroom | App | Factory free |
|---|---:|---:|---:|---:|---:|
| `lab-safe` | `0x66c0` | `0x7000` | `0x940` | `0xb8ff0` | `0x147010` |
| `production-security` | `0x6ef0` | `0x7000` | `0x110` | `0x103600` | `0xfca00` |

The firmware CI-matching host suite passed **76/76 tests**, including the Security 2 integration test. `py_compile`, Ruff on changed Python files, and `git diff --check` passed. GitHub Actions push run [#47844754017](https://github.com/onegri-wakwaw/supa/actions/runs/47844754017) passed **7/7 jobs** for A1 implementation commit `7a8895c0daca216877babc51bba57c373c0a5805`.

These checks do not prove on-device session timeout/disconnect behavior, the Wi-Fi driver accepts the empty configuration, system/PHY/NVS persistence behavior, key/credential zeroization, or board-generated CSR behavior. No certificate issuance, installation, or MQTT connection occurred.
