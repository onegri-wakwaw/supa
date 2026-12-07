#!/usr/bin/env python3
"""Provision one isolated Lab-safe ESP32 over its physically attached USB-UART port."""
import argparse
import getpass
import os
import sys
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path

LAB_TIME_MIN_UNIX = 1735689600
LAB_TIME_MAX_UNIX = 2051222400
UART_BAUD = 115200
MAX_FRAME_BYTES = 256


def encode_wifi_payload(ssid: str, password: str) -> str:
    ssid_bytes = ssid.encode("utf-8")
    password_bytes = password.encode("utf-8")
    if not 1 <= len(ssid_bytes) <= 32:
        raise ValueError("SSID must encode to 1..32 UTF-8 bytes")
    if len(password_bytes) not in (0, *range(8, 64), 64):
        raise ValueError("Wi-Fi password must be empty or 8..64 bytes")
    if len(password_bytes) == 64:
        try:
            text = password_bytes.decode("ascii")
        except UnicodeDecodeError as error:
            raise ValueError("64-byte Wi-Fi password must be ASCII hex") from error
        if any(char not in "0123456789abcdefABCDEF" for char in text):
            raise ValueError("64-byte Wi-Fi password must be hexadecimal")
    return f"WIFI|{ssid_bytes.hex()}|{password_bytes.hex()}"


def encode_time_payload(unix_seconds: int) -> str:
    if isinstance(unix_seconds, bool) or not isinstance(unix_seconds, int):
        raise ValueError("UTC timestamp must be an integer Unix-seconds value")
    if not LAB_TIME_MIN_UNIX <= unix_seconds < LAB_TIME_MAX_UNIX:
        raise ValueError("UTC timestamp is outside the Lab-safe acceptance window")
    return f"TIME|{unix_seconds:010d}"


def encode_frame(body: str) -> bytes:
    try:
        encoded = body.encode("ascii")
    except UnicodeEncodeError as error:
        raise ValueError("Serial frame body must be ASCII") from error
    frame = b"SUPA1|" + encoded + b"|" + f"{zlib.crc32(encoded) & 0xffffffff:08x}".encode("ascii")
    if len(frame) > MAX_FRAME_BYTES:
        raise ValueError("Serial frame exceeds the firmware line limit")
    return frame + b"\n"


def decode_status(line: bytes) -> str:
    try:
        return line.decode("utf-8").strip()
    except UnicodeDecodeError as error:
        raise RuntimeError("Device emitted a non-UTF-8 UART line") from error


def wait_for_ready(port, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        port.write(encode_frame("PING"))
        port.flush()
        try:
            wait_for_status(port, "SUPA1|READY|LAB_SERIAL_ONLY", timeout=1.0)
            return
        except TimeoutError:
            continue
    raise TimeoutError("Timed out waiting for Lab-safe USB-UART firmware readiness")


def wait_for_status(port, expected: str, timeout: float = 60.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        line = port.readline()
        if not line:
            continue
        status = decode_status(line)
        if status == expected:
            return
        if status.startswith("SUPA1|WIFI_FAILED") or status.startswith("SUPA1|WIFI_DISCONNECTED"):
            raise RuntimeError(f"Device reported Wi-Fi failure: {status}")
    raise TimeoutError(f"Timed out waiting for device status {expected!r}")


def receive_csr(port, timeout: float = 15.0) -> str:
    deadline = time.monotonic() + timeout
    started = False
    chunks: list[str] = []
    while time.monotonic() < deadline:
        line = port.readline()
        if not line:
            continue
        text = decode_status(line).rstrip("\r\n")
        if text == "SUPA_CSR_BEGIN":
            if started:
                raise RuntimeError("Device emitted a duplicate CSR start marker")
            started = True
            continue
        if text == "SUPA_CSR_END":
            if not started:
                raise RuntimeError("Device emitted a CSR end marker without a start")
            csr = "".join(chunks)
            if not csr.startswith("-----BEGIN CERTIFICATE REQUEST-----") or not csr.rstrip().endswith(
                "-----END CERTIFICATE REQUEST-----"
            ):
                raise RuntimeError("Captured UART data is not a complete PEM CSR")
            return csr.rstrip() + "\n"
        if started:
            chunks.append(text + "\n")
    raise TimeoutError("Timed out while capturing the public CSR from UART")


def write_public_csr_outside_repository(path_text: str, csr: str) -> Path:
    target = Path(path_text).expanduser().resolve()
    if any((parent / ".git").exists() for parent in (target, *target.parents)):
        raise ValueError("Choose a CSR output path outside the Git working tree")
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="ascii") as stream:
        stream.write(csr)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default=os.environ.get("SUPA_SERIAL_PORT"),
                        help="USB-UART device path (or SUPA_SERIAL_PORT)")
    parser.add_argument("--baud", type=int, default=UART_BAUD)
    parser.add_argument("--csr-output", required=True,
                        help="new CSR file path outside the Git working tree")
    args = parser.parse_args()
    if not args.port:
        parser.error("provide --port or set SUPA_SERIAL_PORT")
    if args.baud != UART_BAUD:
        parser.error("Lab-safe firmware UART baud is fixed at 115200")

    try:
        import serial  # type: ignore[import-not-found]
    except ImportError as error:
        raise RuntimeError("Install the pinned host dependency: pyserial==3.5") from error

    with serial.Serial(args.port, args.baud, timeout=0.25, write_timeout=2) as port:
        print("Waiting for SUPA Lab-safe USB-UART firmware...")
        wait_for_ready(port, timeout=30)
        print("Device ready. Physical USB-UART access is the Lab-safe trust boundary.")
        ssid = input("Test Wi-Fi SSID: ")
        password = getpass.getpass("Test Wi-Fi password (hidden; empty for open network): ")
        frame = encode_frame(encode_wifi_payload(ssid, password))
        port.write(frame)
        port.flush()
        wait_for_status(port, "SUPA1|WIFI_ACCEPTED")
        wait_for_status(port, "SUPA1|WIFI_CONNECTED", timeout=60)

        now = datetime.now(timezone.utc)
        print(f"Operator laptop UTC: {now.isoformat(timespec='seconds')}")
        print("Confirm the laptop clock is synchronized (NTP or equivalent).")
        if input("Type SYNC to authorize this UTC time for this boot: ").strip() != "SYNC":
            raise RuntimeError("Operator did not confirm the laptop clock")
        time_frame = encode_frame(encode_time_payload(int(time.time())))
        port.write(time_frame)
        port.flush()
        wait_for_status(port, "SUPA1|TIME_ACCEPTED")
        csr = receive_csr(port)
        output = write_public_csr_outside_repository(args.csr_output, csr)
        wait_for_status(port, "SUPA1|CSR_READY", timeout=5)
        print(f"Public firmware CSR captured: {output}")
        print("The private key remains in device RAM; no private key is exported.")
        print("Wi-Fi credentials and operator UTC are session-only and not persisted.")
        return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, TimeoutError, ValueError) as error:
        print(f"LAB USB-UART PROVISIONING FAILED: {error}", file=sys.stderr)
        raise SystemExit(1)
