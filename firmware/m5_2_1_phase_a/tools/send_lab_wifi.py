#!/usr/bin/env python3
"""Send one RAM-only Wi-Fi configuration over the authenticated SUPA BLE session."""
import asyncio
import getpass
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

LAB_TIME_MIN_UNIX = 1735689600  # 2025-01-01T00:00:00Z
LAB_TIME_MAX_UNIX = 2051222400  # 2035-01-01T00:00:00Z


def encode_time_payload(unix_seconds: int) -> str:
    if isinstance(unix_seconds, bool) or not isinstance(unix_seconds, int):
        raise ValueError("UTC timestamp must be an integer Unix-seconds value")
    if not LAB_TIME_MIN_UNIX <= unix_seconds < LAB_TIME_MAX_UNIX:
        raise ValueError("UTC timestamp is outside the Lab-safe acceptance window")
    return f"v1:{unix_seconds:010d}"


def confirm_operator_clock() -> None:
    now = datetime.now(timezone.utc)
    print(f"Operator laptop UTC: {now.isoformat(timespec='seconds')}")
    print("Confirm the laptop clock is synchronized (NTP or equivalent).")
    if input("Type SYNC to authorize this UTC time for this boot: ").strip() != "SYNC":
        raise RuntimeError("Operator did not confirm the laptop clock")


def load_esp_prov():
    idf_path = os.environ.get("IDF_PATH")
    if not idf_path:
        raise RuntimeError("Activate ESP-IDF 5.5.2 first (IDF_PATH is unset)")
    idf = Path(idf_path)
    esp_prov_dir = idf / "tools" / "esp_prov"
    protocomm_python = idf / "components" / "protocomm" / "python"
    if not (esp_prov_dir / "esp_prov.py").is_file():
        raise RuntimeError(f"ESP-IDF esp_prov.py not found under {esp_prov_dir}")
    sys.path.insert(0, str(protocomm_python))
    sys.path.insert(0, str(esp_prov_dir))
    import esp_prov  # type: ignore[import-not-found]
    return esp_prov


def encode_wifi_payload(ssid: str, password: str) -> str:
    ssid_bytes = ssid.encode("utf-8")
    password_bytes = password.encode("utf-8")
    if not 1 <= len(ssid_bytes) <= 32:
        raise ValueError("SSID must encode to 1..32 UTF-8 bytes")
    if len(password_bytes) not in (0, *range(8, 64), 64):
        raise ValueError("Wi-Fi password must be empty or 8..64 bytes")
    if len(password_bytes) == 64:
        try:
            password_bytes.decode("ascii")
        except UnicodeDecodeError as error:
            raise ValueError("64-byte Wi-Fi password must be ASCII hex") from error
        if any(char not in "0123456789abcdefABCDEF" for char in password_bytes.decode("ascii")):
            raise ValueError("64-byte Wi-Fi password must be hexadecimal")
    return f"v1:{ssid_bytes.hex()}:{password_bytes.hex()}"


async def main() -> int:
    esp_prov = load_esp_prov()
    service_name = input("BLE service name shown by the device: ").strip()
    if not service_name:
        raise ValueError("BLE service name cannot be empty")
    username = input("Security 2 username [supa-m521]: ").strip() or "supa-m521"
    pop = getpass.getpass("Per-device lab PoP (input hidden): ")
    if not pop:
        raise ValueError("PoP cannot be empty")
    ssid = input("Test Wi-Fi SSID: ")
    password = getpass.getpass("Test Wi-Fi password (input hidden; empty for open network): ")
    payload = encode_wifi_payload(ssid, password)
    confirm_operator_clock()

    transport = await esp_prov.get_transport("ble", service_name)
    if transport is None:
        raise RuntimeError("Could not connect to the BLE provisioning service")
    try:
        sec_patch = await esp_prov.get_sec_patch_ver(transport)
        security = esp_prov.get_security(2, sec_patch, username, pop)
        if security is None or not await esp_prov.establish_session(transport, security):
            raise RuntimeError("Security 2 session failed; check the one-device PoP")
        request = esp_prov.prov.custom_data_request(security, payload)
        encrypted_response = await transport.send_data("custom-data", request)
        response_bytes = (encrypted_response.encode("latin-1")
                          if isinstance(encrypted_response, str)
                          else bytes(encrypted_response))
        response = security.decrypt_data(response_bytes)
        if response.rstrip(b"\x00").decode("utf-8") != "CONFIG_ACCEPTED":
            raise RuntimeError("Device rejected the custom Wi-Fi configuration request")
        print("The device accepted the Wi-Fi configuration request.")
        input("Wait for UART log 'Wi-Fi connected', then press Enter to send UTC: ")

        # Timestamp is generated only after the device reports Wi-Fi connected.
        # It is protected by the same authenticated Security 2 session as Wi-Fi.
        time_payload = encode_time_payload(int(time.time()))
        time_request = esp_prov.prov.custom_data_request(security, time_payload)
        encrypted_time_response = await transport.send_data("lab-time", time_request)
        time_response_bytes = (
            encrypted_time_response.encode("latin-1")
            if isinstance(encrypted_time_response, str)
            else bytes(encrypted_time_response)
        )
        time_response = security.decrypt_data(time_response_bytes)
        if time_response.rstrip(b"\x00").decode("utf-8") != "TIME_ACCEPTED":
            raise RuntimeError("Device rejected the operator UTC time")
        print("The device accepted operator UTC for this boot only.")
        print("The clock value is volatile and must be supplied again after reboot.")
        print("Check the UART log for connection state; credentials are not printed here.")
        return 0
    finally:
        await transport.disconnect()


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except (OSError, RuntimeError, ValueError) as error:
        print(f"LAB WI-FI CONFIG FAILED: {error}", file=sys.stderr)
        raise SystemExit(1)
