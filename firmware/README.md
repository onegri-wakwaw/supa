# ESP32 Firmware

Firmware will be organized around reusable platform services and separately configured device profiles.

Expected capabilities:
- MQTT over TLS with per-device credentials and topic ACLs.
- Versioned telemetry, heartbeat, status, command, and acknowledgement payloads.
- Watchdog, bounded reconnect/backoff, local buffering where appropriate, and OTA policy.
- Sensor calibration metadata and health diagnostics.
- Local safety interlocks and failsafe behavior for actuators.

For long cable runs and electrically noisy environments, prefer suitable industrial interfaces such as RS-485/Modbus where appropriate. Never make cloud connectivity a prerequisite for safe local operation.

## Pinned firmware toolchain

The M5.2.1 ESP32 POC currently keeps ESP-IDF 5.5.2 and
`espressif/network_provisioning` 1.4.0 pinned in the manifest, lockfile,
and CI container. This is a deliberate compatibility hold for the current
ESP32-WROOM-32U provisioning/security baseline, not an assertion that these
are the newest upstream releases.

ESP-IDF 6.x includes breaking changes to legacy peripheral drivers and crypto
APIs. Even a 5.5.x patch refresh requires regenerating `dependencies.lock`
with the ESP-IDF Component Manager (never edit that file manually), rebuilding
both production-security and lab-safe profiles, and the isolated
`ble-provisioning-lab` profile used for physical BLE Security 2 validation,
rerunning host-side security
tests, and reviewing hardware compatibility before changing the baseline.
Keep that migration separate from the host/backend/Android dependency refresh.
