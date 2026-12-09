# M5.2.1 Lab-safe UART cross-language regression

## Purpose and boundary

This regression exercises the actual Python Lab-safe frame encoder against the same portable C UART decoder used by the Lab-safe ESP-IDF firmware. It protects the `SUPA1|<body>|<CRC32>\n` framing shared by host tooling and firmware without opening a serial port or communicating with an ESP32. CRC32 is accidental-corruption detection, not authentication.

This is host-side software evidence only. It does not establish physical A3 readiness, UART electrical behavior, ESP-IDF build success, or any certificate/MQTT acceptance.

## Design

- `main/lab_uart_frame.c` and `.h` own the portable line-byte consumption, LF/CRLF handling, CRC32 frame decoder, and Registry UUID v4 identity parser.
- The Lab-safe firmware calls these same functions; `main/CMakeLists.txt` includes the C source in the Lab-safe component. The Wi-Fi/time-specific parsers remain in `app_main_lab_safe.c`.
- `tools/test_lab_uart_frame.py` compiles that exact C source as a temporary host shared library and calls it through `ctypes`. Each test constructs wire bytes with the production Python `send_lab_wifi.encode_frame()` function.
- The temporary library is created under the system temporary directory and removed after the test. No generated binaries are added to the repository.

## Covered behavior

- Python-encoded PING and canonical UUID v4 DEVICE frames are decoded by C; DEVICE identity is parsed into the firmware identity buffer.
- LF and CRLF terminators are accepted.
- Wrong CRC, a non-hexadecimal CRC digit, malformed/truncated checksum, invalid frame prefix (with a separately verified correct CRC over its body), invalid UUID version, embedded NUL, and an overlong line are rejected.
- The source-level firmware tests assert that the Lab-safe entrypoint delegates to the shared decoder/parser.

## Local validation

Run from the repository root:

```sh
.venv/bin/python -m unittest discover -s firmware/m5_2_1_phase_a/tools -p 'test_lab_uart_frame.py' -v
.venv/bin/python -m pytest -q firmware/m5_2_1_phase_a/tools/test_lab_safe_source.py
```

Observed on this branch:

- Cross-language regression: **9 passed**.
- Full firmware-tools suite: **121 passed, 1 skipped, 44 subtests passed**.
- Ruff on `test_lab_uart_frame.py`, Python byte-compilation of the firmware-tools Python files, and `git diff --check`: passed.
- Ruff over the entire firmware-tools directory reports six pre-existing findings in `build_profile.py`, `test_send_a3_live_session.py`, `test_validate_lab_certificate.py`, and `validate_lab_certificate.py`; these unrelated files were not changed.

The CI firmware host-test command also includes `test_lab_uart_frame.py`.

No serial device, physical ESP32, ESP-IDF build, or board test was used for this regression. A firmware build still requires an available ESP-IDF environment; this workstation session did not have `IDF_PATH`/`idf.py` available.
