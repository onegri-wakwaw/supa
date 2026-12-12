# M5.2.1 A3 Lab-safe UART identity probe

## Scope

`send_a3_live_session.py --identity-probe-only` is a bounded diagnostic mode for checking the Lab-safe firmware's UART Registry identity handshake. It shares the regular helper's port, baud, timeouts, READY wait, DEVICE frame encoder, and allowlisted status diagnostics.

This mode performs only these operations:

1. Open the configured UART port at the normal 115200 baud and serial timeouts.
2. Wait for `SUPA1|READY|LAB_SERIAL_ONLY` using the existing readiness helper (which may transmit PING frames to request the banner).
3. Send one `DEVICE|<canonical Registry UUID v4>` frame via `send_registry_device_identity()`.
4. Wait for `SUPA1|DEVICE_ID_ACCEPTED` or the bounded helper's status failure/timeout diagnostics.
5. Close the port through the serial context manager and exit immediately.

Enrollment-only options such as certificate inputs, CSR output, API issuance, and MQTT parameters are neither required nor accepted together with probe-only mode. The probe branch returns before normal enrollment validation and workflow. It never calls Wi-Fi credential input/sending, time/SYNC encoding, CSR capture, token reading, issuance APIs, certificate material handling/sending, or MQTT validation.

## Software verification

Unit tests use a fake serial port; they do not access a real serial device or ESP32. They verify exactly one DEVICE frame, stop immediately after the acceptance status, print only the shared allowlisted diagnostics on failure, close serial on both success and failure, and guard the Wi-Fi/SYNC/CSR/token/issuance/certificate/MQTT functions against invocation.

This is software-only evidence. It does not establish UART delivery, physical A3 acceptance, certificate issuance, or physical enrollment readiness.
