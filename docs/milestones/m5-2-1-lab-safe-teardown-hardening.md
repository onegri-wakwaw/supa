# M5.2.1 Lab-safe Session Teardown Hardening

**Status (2026-12-07):** software-only implementation and static validation completed on `feat/m5.2.1-phase-a-esp32-poc`. No board, serial port, flash, NVS, or eFuse was accessed. This report does not authorize hardware testing or flashing; the existing gate remains **NO-GO**.

## Scope

The Lab-safe entry point now attempts bounded session teardown for invalid serial input, failed initialization/configuration/connect, Wi-Fi timeout/disconnect, invalid operator time, CSR-generation failure, and controlled restart. Serial reads have a 120-second deadline with short polling intervals, bounded line size, NUL rejection, and disconnect checks while awaiting input. Resources are released only when their ownership flags indicate successful acquisition.

The teardown sequence is:

1. Zeroize application-owned UART line/body, Wi-Fi config, CSR text, device ID, and initialized private-key context.
2. If Wi-Fi is started, request disconnect. When the disconnect request succeeds, wait up to five seconds for the station-disconnected event; an already-disconnected/not-started response is treated as disconnected per the ESP-IDF status result.
3. While the station is disconnected but still started and its interface/control block remains available, set `WIFI_STORAGE_RAM` and submit an empty `WIFI_IF_STA` config. This call is before `esp_wifi_stop()` because ESP-IDF 5.5.2 documents that stop frees the station control block, while `esp_wifi_set_config()` requires the selected interface to be enabled.
4. If the empty-config call fails, log and retain the pending-config state, and do not stop/deinitialize Wi-Fi or destroy its dependent netif/event resources as if the clear succeeded. Once config is cleared, stop Wi-Fi; only on successful stop unregister the owned Wi-Fi/IP event handlers.
5. Request Wi-Fi deinit only when stopped and no STA config clear remains pending. Destroy the default station netif only after Wi-Fi deinit succeeds; delete the default event loop only after dependent resources/handlers are released; delete the event group only when teardown preconditions are met.
6. On controlled failure/restart, log incomplete cleanup and call `esp_restart()`. A shutdown handler is registered before session initialization and performs another cleanup attempt on ESP-IDF's controlled restart path.

Cleanup is best-effort and idempotent by tracked ownership/state. Teardown API errors, including setting RAM storage, clearing config, waiting for disconnect, stopping, and deinitializing, are logged with the operation and returned as a non-OK cleanup result; they are not reported as success. The source preserves resource flags and pending configuration after failures and gates dependent release calls. A later controlled-shutdown cleanup may retry. ESP-IDF documents its shutdown handler for `esp_restart()`; abrupt power loss, panic, watchdog reset, or other reset paths are not claimed to invoke this cleanup.

## Security boundaries and nonclaims

- `mbedtls_platform_zeroize()` targets application-owned buffers and key context. It does not prove that copies in driver/internal allocations, CPU registers, allocator remnants, or silicon memory are erased.
- `WIFI_STORAGE_RAM`, a successful empty-config API call, Wi-Fi stop/deinit, and `wifi_init.nvs_enable = 0` do not establish that every Wi-Fi/ESP-IDF component has erased all credential copies or that PHY/system persistence is absent. API success is not a secure-erasure guarantee.
- No NVS erase/reset API is called. No broad “zero flash writes” claim is made. PHY calibration persistence remains separate and unresolved.
- CSR output is public and remains captured externally if a host records it; application cleanup clears only the resident CSR buffer.
- Error cleanup followed by restart attempts to shorten sensitive-data lifetime but is not a secure-erase guarantee. Physical memory inspection, driver-state observation, and runtime failure testing remain unperformed.
- Lab-safe remains USB-UART serial-only, isolated-lab-only, and intended for disposable credentials. It does not acquire production-security BLE Security 2/PoP behavior.

## Software validation

For commit `772f44ec9bb55634a05a03e1a51f751ccebdc8bc`, both ESP-IDF 5.5.2 profile builds and validators passed, and the bootloader guard remains at `0x100` minimum:

| Profile | Bootloader | Limit | Headroom | App | Factory free |
|---|---:|---:|---:|---:|---:|
| `lab-safe` | `0x66c0` | `0x7000` | `0x940` | `0xb93a0` | `0x146c60` |
| `production-security` | `0x6ef0` | `0x7000` | `0x110` | `0x103600` | `0xfca00` |

For this commit, `py_compile` passed for the serial helper and lab-certificate validator; **59/59** firmware host tests passed, including source-policy tests for cleanup order, ownership/idempotence, restart/shutdown paths, buffer zeroization, and forbidden NVS erase/reset calls/unsupported erasure claims. `git diff --check` passed. GitHub Actions CI passed **7/7 jobs** for push run [#592](https://github.com/onegri-wakwaw/supa/actions/runs/47812559981) and **7/7 jobs** for the pull request run [#47812567481](https://github.com/onegri-wakwaw/supa/actions/runs/47812567481); both runs tested this commit.

These checks establish compilation and host/source-level policy only; they do not prove the disconnect event arrives within the runtime deadline, the empty STA config is accepted on hardware, Wi-Fi driver/internal credential copies are erased, PHY/NVS behavior, CSR generation on a board, or reboot zeroization. The empty-config call is only an API request and its success does not prove secure credential erasure. Driver-held credential erasure and PHY/NVS behavior remain unverified.

## Physical gate

The persistent operator-provided backup remains unverified, the actual board partition table and NVS contents remain unknown, and no compatible read-only NVS inspection has been performed. Do not access the board/serial port, inspect or write flash/NVS/eFuses, erase, flash, or change eFuses. The existing NO-GO remains until backup verification, safe read-only layout/NVS inspection, risk review, and separate explicit Product Owner authorization for a specific image are complete.
