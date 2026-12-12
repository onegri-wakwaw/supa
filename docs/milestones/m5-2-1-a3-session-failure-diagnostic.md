# M5.2.1 A3 — Live Session Failure Diagnostic

**Disposition: root cause not proven; physical A3 remains NO-GO.** This investigation used source and synthetic host tests only. No serial port was opened and no data was sent to the ESP32.

## Executive finding

The reported sequence ends with `SUPA1|SESSION_FAILED` while the helper waits for `SUPA1|DEVICE_ID_ACCEPTED`. The helper's source calls `send_registry_device_identity()` before this wait, so on the reported code path it attempted a host write; the existing output does not prove the ESP32 received the complete frame, accepted its CRC, or parsed the UUID.

No source-level mismatch was found between the host's DEVICE frame and the firmware's documented decoder:

- body: ASCII `DEVICE|<canonical lowercase UUID v4>`;
- frame: `SUPA1|<body>|<eight lowercase hex CRC32(body)>\n`;
- CRC: IEEE CRC-32 (reflected polynomial `0xedb88320`, initial/final XOR `0xffffffff`), equivalent to Python `zlib.crc32`;
- firmware accepts LF and removes an optional CR immediately before it;
- both sides require a lowercase canonical UUID v4; firmware additionally requires that identity not already be set;
- host baud is fixed at 115200, matching the helper's Lab-safe serial contract.

There is no firmware-side UART frame/CRC/UUID counter or acknowledgement carrying a rejection reason. Existing `test_send_lab_wifi.py` verifies that the host emits a well-formed DEVICE frame and CRC, but it does not run the firmware's C `read_uart_line()`, `decode_serial_frame()`, or `parse_device_identity_frame()` against that frame. The source test checks selected C source strings and ordering, not C behavior.

## Communication and failure path

1. `send_a3_live_session.py` opens the serial port using `args.baud` (default 115200; other baud values are rejected), waits for READY, writes the identity frame, and then waits up to 10 seconds for `DEVICE_ID_ACCEPTED` (`firmware/m5_2_1_phase_a/tools/send_a3_live_session.py`, lines 597–600 and 633–642).
2. `send_registry_device_identity()` validates the Registry UUID, calls `encode_frame("DEVICE|..." )`, writes the resulting bytes, flushes, and best-effort zeroizes its mutable frame (`firmware/m5_2_1_phase_a/tools/send_lab_wifi.py`, lines 208–218).
3. `encode_frame()` places the ASCII body between `SUPA1|` and `|<8-hex CRC>`, appending LF; `zlib.crc32()` is computed over the body only (`send_lab_wifi.py`, lines 243–265).
4. Firmware `read_uart_line()` reads stdin one byte at a time through LF, bounds the read, strips optional CR, and can return `ESP_ERR_TIMEOUT`, `ESP_ERR_INVALID_SIZE`, `ESP_ERR_INVALID_ARG`, or `ESP_FAIL` (`firmware/m5_2_1_phase_a/main/app_main_lab_safe.c`, lines 236–308).
5. `decode_serial_frame()` checks the prefix, final CRC separator/length, hex encoding, and CRC; CRC mismatch returns `ESP_ERR_INVALID_CRC` (`app_main_lab_safe.c`, lines 310–335).
6. `parse_device_identity_frame()` checks the `DEVICE|` prefix, unset current ID, exact canonical lowercase UUID v4; parse rejection returns `ESP_ERR_INVALID_ARG` (`app_main_lab_safe.c`, lines 103–120 and 337–349).
7. The READY-to-identity loop calls those three steps in order. On a successful identity it clears the line/body and emits `DEVICE_ID_ACCEPTED` (`app_main_lab_safe.c`, lines 1517–1555). A rejected UART/read/frame/identity input calls `reject_uart_input()`, which clears application-owned buffers, emits `SUPA1|INPUT_REJECTED`, logs an ESP-IDF error, then `fail_closed()` logs the same numeric cause and emits `SUPA1|SESSION_FAILED` via restart (`app_main_lab_safe.c`, lines 1245–1259).
8. **Follow-up source correction:** the `DEVICE_ID_TIMEOUT` branch is not the default result when no UART bytes arrive. Both the outer DEVICE wait and the first `read_uart_line()` use 120-second timeouts. When the line reader returns `ESP_ERR_TIMEOUT`, the caller immediately routes it through `reject_uart_input()`, producing `INPUT_REJECTED`, the UART-line stage/error, and `SESSION_FAILED`; the outer `DEVICE_ID_TIMEOUT` is reached only if control returns to the top of the loop after a completed frame. The earlier statement that a silent UART necessarily produces only `DEVICE_ID_TIMEOUT` was incorrect.

Thus the displayed `SESSION_FAILED` is evidence that the firmware emitted its generic failure status. On this pre-acceptance path, the source makes UART/input rejection the leading explanation, but the actual failing branch and its code cannot be established from the saved host output. In particular, it does **not** establish that the DEVICE body was parsed and UUID rejected: frame read, envelope/CRC decode, identity parse, or disconnect while reading remain distinguishable only with the omitted diagnostic evidence. No conclusion that a host/firmware framing bug exists is supported by the source comparison and host-only tests.

## Diagnostic change

`firmware/m5_2_1_phase_a/tools/send_lab_wifi.py` now retains `SUPA1|INPUT_REJECTED` and extracts only a strict allowlist of two firmware ESP_LOGE templates (`UART frame rejected` and `Lab-safe session failed`) with their numeric ESP-IDF error code. ANSI severity coloring is stripped only to match the allowlist. The helper does not print arbitrary serial lines, timestamps, raw frame data, or payloads. This shared helper is also imported by the A3 live-session helper.

The regression tests assert that:

- an INPUT_REJECTED plus allowlisted ESP-IDF log and SESSION_FAILED produces the safe numeric code;
- timestamp and ANSI formatting are not copied into the result;
- an unrecognized line containing a fake password/payload is omitted.

This improves observability only. It does not fix a demonstrated wire-protocol bug or prove the hardware root cause.

## ESP-IDF error code guide

The firmware currently reports codes as hexadecimal numeric `esp_err_t` values. For the candidate ingress paths, standard ESP-IDF values are:

| Code | Symbol | Relevant interpretation |
|---|---|---|
| `0x00000102` | `ESP_ERR_INVALID_ARG` | malformed prefix/CRC hex, invalid byte, or UUID/body parse rejection; alone it does not distinguish these |
| `0x00000103` | `ESP_ERR_INVALID_STATE` | already-set identity or Wi-Fi-disconnect state while the UART reader is active |
| `0x00000104` | `ESP_ERR_INVALID_SIZE` | overlong frame, bad CRC field length, or other bounded-size failure |
| `0x00000107` | `ESP_ERR_TIMEOUT` | first UART line read can time out into generic rejection (including when no bytes arrive); the outer `DEVICE_ID_TIMEOUT` occurs only if the loop resumes after processing a frame |
| `0x00000109` | `ESP_ERR_INVALID_CRC` | complete frame received but CRC32 mismatch |
| `0xffffffff` | `ESP_FAIL` (cast for logging) | generic I/O failure; `read_uart_line()` can return this when stdin read/setup fails |

At the time of the original check the host environment lacked ESP-IDF headers. A follow-up compile in the pinned `espressif/idf:v5.5.2` container verified these values against `/opt/esp/idf/components/esp_common/include/esp_err.h`; the same follow-up also built both profile variants. See [the DEVICE identity UART follow-up](m5-2-1-a3-device-identity-uart-investigation.md). A numeric diagnostic must still be interpreted with its stage and surrounding status; it is not proof by itself that a particular UUID was wrong.

## Tests and verification actually run

- `cd firmware/m5_2_1_phase_a/tools && python -c 'import unittest; suite=unittest.defaultTestLoader.discover(".", pattern="test_send_lab_wifi.py"); result=unittest.TextTestRunner(verbosity=2).run(suite); raise SystemExit(not result.wasSuccessful())'` — **29 passed**.
- `cd firmware/m5_2_1_phase_a/tools && python -m unittest test_send_a3_live_session test_lab_safe_source test_a3_protocol test_send_lab_time test_validate_lab_certificate test_csr_profile` — **70 passed**.
- `.venv/bin/python -m pytest -q firmware/m5_2_1_phase_a/tools` — **112 passed, 1 skipped, 42 subtests passed**. Skip is the ESP-IDF-dependent integration test because `IDF_PATH` is unset. This full suite ran before the final wording-only improvement in the helper error text; the final targeted tests are rerun after that improvement.
- `python -m ruff check firmware/m5_2_1_phase_a/tools/send_lab_wifi.py firmware/m5_2_1_phase_a/tools/test_send_lab_wifi.py` — **passed before final wording-only improvement; rerun in final verification**.
- `python -m py_compile firmware/m5_2_1_phase_a/tools/send_lab_wifi.py firmware/m5_2_1_phase_a/tools/test_send_lab_wifi.py` — **passed before final wording-only improvement; rerun in final verification**.
- `git diff --check` — **passed before final wording-only improvement; rerun in final verification**.
- No ESP-IDF firmware build was run because `IDF_PATH`/`idf.py` are unavailable. No hardware diagnostic, serial session, flash, erase, reset, or power-cycle was performed.

## Safe next diagnostic step

Do not repeat A3 issuance or proceed to token entry based only on this helper change. First inspect an already-existing, sanitized serial capture if one exists, without opening the serial device or exposing credentials. If another live session is later explicitly authorized, use the updated host helper and record only its sanitized failure line/status. A code of `0x109` would establish CRC mismatch; `0x102` still requires stage/context because it also represents UUID/argument rejection; `0x103`, `0x104`, `0x107`, or `0xffffffff` directs investigation to the corresponding state/size/timeout/I/O path. Do not infer delivery from `port.write()` alone. A separate software regression that executes the C decoder against host-produced frames would be needed to prove C/Python round-trip behavior; it is not present in this change.

## Change scope and safety

Investigation changes are limited to:

- `firmware/m5_2_1_phase_a/tools/send_lab_wifi.py`
- `firmware/m5_2_1_phase_a/tools/test_send_lab_wifi.py`
- `docs/milestones/m5-2-1-a3-session-failure-diagnostic.md`

Existing unrelated modifications in the working tree were preserved and are not part of this investigation change. No secret, Wi-Fi payload, enrollment token, private key, or raw frame was added to this report.
