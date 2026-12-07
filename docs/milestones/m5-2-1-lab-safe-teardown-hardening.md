# M5.2.1 Lab-safe Session Teardown Hardening

**Status (2026-12-07):** software-only implementation and static validation completed on `feat/m5.2.1-phase-a-esp32-poc`. No board, serial port, flash, NVS, or eFuse was accessed. This report does not authorize hardware testing or flashing; the existing gate remains **NO-GO**.

## Scope

The Lab-safe entry point now attempts bounded session teardown for invalid serial input, failed initialization/configuration/connect, Wi-Fi timeout/disconnect, invalid operator time, CSR-generation failure, and controlled restart. Serial reads have a 120-second deadline with short polling intervals, bounded line size, NUL rejection, and disconnect checks while awaiting input. Resources are released only when their ownership flags indicate successful acquisition.

The teardown sequence is:

1. Zeroize application-owned UART line/body, Wi-Fi config, CSR text, device ID, and initialized private-key context.
2. Unregister the owned Wi-Fi and IP event-handler instances.
3. If Wi-Fi is started, request disconnect, then stop it.
4. Once stopped, set RAM storage and submit an empty STA configuration, then request Wi-Fi deinit.
5. Destroy the default station netif only after Wi-Fi deinit succeeds; delete the default event loop only after dependent resources/handlers are released; delete the event group only when teardown preconditions are met.
6. On controlled failure/restart, log incomplete cleanup and call `esp_restart()`. A shutdown handler is registered before session initialization and performs another cleanup attempt on ESP-IDF's controlled restart path.

Cleanup is best-effort and idempotent by tracked ownership/state. The source logs the first API error while continuing independent cleanup steps; if a resource cannot be released, state flags preserve that fact and later dependent resources are not removed. ESP-IDF documents its shutdown handler for `esp_restart()`; abrupt power loss, panic, watchdog reset, or other reset paths are not claimed to invoke this cleanup.

## Security boundaries and nonclaims

- `mbedtls_platform_zeroize()` targets application-owned buffers and key context. It does not prove that copies in driver/internal allocations, CPU registers, allocator remnants, or silicon memory are erased.
- `WIFI_STORAGE_RAM`, empty config submission, Wi-Fi stop/deinit, and `wifi_init.nvs_enable = 0` do not establish that every Wi-Fi/ESP-IDF component has erased all credential copies or that PHY/system persistence is absent.
- No NVS erase/reset API is called. No broad “zero flash writes” claim is made. PHY calibration persistence remains separate and unresolved.
- CSR output is public and remains captured externally if a host records it; application cleanup clears only the resident CSR buffer.
- Error cleanup followed by restart attempts to shorten sensitive-data lifetime but is not a secure-erase guarantee. Physical memory inspection, driver-state observation, and runtime failure testing remain unperformed.
- Lab-safe remains USB-UART serial-only, isolated-lab-only, and intended for disposable credentials. It does not acquire production-security BLE Security 2/PoP behavior.

## Software validation

Using `espressif/idf:v5.5.2`, both profile builds and validators passed. The bootloader guard remains at `0x100` minimum:

| Profile | Bootloader | Limit | Headroom | App | Factory free |
|---|---:|---:|---:|---:|---:|
| `lab-safe` | `0x66c0` | `0x7000` | `0x940` | `0xb9170` | `0x146e90` |
| `production-security` | `0x6ef0` | `0x7000` | `0x110` | `0x103600` | `0xfca00` |

`py_compile` passed for the serial helper and lab-certificate validator; **58/58** firmware host tests passed, including source-policy tests for cleanup order, ownership/idempotence, restart/shutdown paths, buffer zeroization, and forbidden NVS erase/reset calls/unsupported erasure claims. `git diff --check` passed. A full GitHub Actions workflow was not run.

These checks establish compilation and host/source-level policy only; they do not prove the event order succeeds on hardware, UART polling semantics in the target runtime, real Wi-Fi driver cleanup, PHY/NVS behavior, CSR generation on a board, or reboot zeroization.

## Physical gate

The persistent operator-provided backup remains unverified, the actual board partition table and NVS contents remain unknown, and no compatible read-only NVS inspection has been performed. Do not access the board/serial port, inspect or write flash/NVS/eFuses, erase, flash, or change eFuses. The existing NO-GO remains until backup verification, safe read-only layout/NVS inspection, risk review, and separate explicit Product Owner authorization for a specific image are complete.
