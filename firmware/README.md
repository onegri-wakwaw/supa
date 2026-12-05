# ESP32 Firmware

Firmware will be organized around reusable platform services and separately configured device profiles.

Expected capabilities:
- MQTT over TLS with per-device credentials and topic ACLs.
- Versioned telemetry, heartbeat, status, command, and acknowledgement payloads.
- Watchdog, bounded reconnect/backoff, local buffering where appropriate, and OTA policy.
- Sensor calibration metadata and health diagnostics.
- Local safety interlocks and failsafe behavior for actuators.

For long cable runs and electrically noisy environments, prefer suitable industrial interfaces such as RS-485/Modbus where appropriate. Never make cloud connectivity a prerequisite for safe local operation.
