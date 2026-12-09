#!/usr/bin/env python3
"""Provision one isolated Lab-safe ESP32 over its physically attached USB-UART port."""
import argparse
import base64
import hashlib
import os
import re
import sys
import termios
import time
import zlib
from datetime import UTC, datetime
from pathlib import Path

LAB_TIME_MIN_UNIX = 1735689600
LAB_TIME_MAX_UNIX = 2051222400
DEVICE_UUID_PATTERN = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
)
UART_BAUD = 115200
MAX_FRAME_BYTES = 256
_SAFE_FIRMWARE_ERROR = re.compile(
    r"E \(\d+\) supa_lab_serial: "
    r"(?P<message>UART frame rejected|Lab-safe session failed) "
    r"\(error (?P<code>0x[0-9a-fA-F]{1,8})\)"
)
_SAFE_REJECTION_STAGES = {
    "UART_LINE_COLLECTION": "UART byte/line collection",
    "FRAME_PREFIX_OR_CRC_SYNTAX": "frame prefix/CRC syntax",
    "FRAME_CRC_MISMATCH": "frame CRC mismatch",
    "DEVICE_BODY_OR_UUID": "DEVICE body/UUID",
    "DUPLICATE_IDENTITY_STATE": "duplicate/already-populated identity state",
    "DEVICE_ID_REQUIRED": "DEVICE identity required before Wi-Fi",
}


def _zeroize(buffer: bytearray) -> None:
    for index in range(len(buffer)):
        buffer[index] = 0


def _append_hex(destination: bytearray, source: bytearray) -> None:
    digits = b"0123456789abcdef"
    for value in source:
        destination.append(digits[value >> 4])
        destination.append(digits[value & 0x0F])


def _valid_utf8(buffer: bytearray) -> bool:
    index = 0
    while index < len(buffer):
        lead = buffer[index]
        if lead <= 0x7F:
            index += 1
            continue
        if 0xC2 <= lead <= 0xDF:
            width = 2
        elif 0xE0 <= lead <= 0xEF:
            width = 3
        elif 0xF0 <= lead <= 0xF4:
            width = 4
        else:
            return False
        if index + width > len(buffer):
            return False
        second = buffer[index + 1]
        if not 0x80 <= second <= 0xBF:
            return False
        if (lead == 0xE0 and second < 0xA0) or (lead == 0xED and second > 0x9F):
            return False
        if (lead == 0xF0 and second < 0x90) or (lead == 0xF4 and second > 0x8F):
            return False
        for offset in range(2, width):
            if not 0x80 <= buffer[index + offset] <= 0xBF:
                return False
        index += width
    return True


def encode_wifi_payload(ssid: str, password: bytes | bytearray) -> bytearray:
    """Return the firmware's ASCII WIFI body; caller must zeroize the result."""
    ssid_bytes = bytearray()
    password_bytes = bytearray()
    payload = bytearray()
    try:
        try:
            ssid_bytes = bytearray(ssid, "utf-8")
            password_bytes = bytearray(password)
        except (TypeError, ValueError, UnicodeEncodeError):
            raise ValueError("SSID must be text and password must be hidden-input bytes") from None
        if not _valid_utf8(password_bytes):
            raise ValueError("Password must be valid UTF-8")
        if not 1 <= len(ssid_bytes) <= 32:
            raise ValueError("SSID must encode to 1..32 UTF-8 bytes")
        if len(password_bytes) != 0 and not 8 <= len(password_bytes) <= 64:
            raise ValueError("Wi-Fi password must be empty or 8..64 bytes")
        if len(password_bytes) == 64 and any(
            value not in b"0123456789abcdefABCDEF" for value in password_bytes
        ):
            raise ValueError("64-byte Wi-Fi password must be hexadecimal ASCII")

        payload.extend(b"WIFI|")
        _append_hex(payload, ssid_bytes)
        payload.append(ord("|"))
        _append_hex(payload, password_bytes)
        return payload
    except BaseException:
        _zeroize(payload)
        raise
    finally:
        _zeroize(ssid_bytes)
        _zeroize(password_bytes)


def _write_all(fd: int, data: bytes, write=None) -> None:
    write = os.write if write is None else write
    view = memoryview(data)
    while view:
        written = write(fd, view)
        if written <= 0:
            raise OSError("TTY write did not make progress")
        view = view[written:]


def read_hidden_password(
    prompt: str = "Test Wi-Fi password (hidden; empty for open network): ",
    *,
    _open=None,
    _tcgetattr=None,
    _tcsetattr=None,
    _read=None,
    _write=None,
    _close=None,
) -> bytearray:
    """Read password bytes from a controlling TTY while terminal echo is disabled."""
    _open = os.open if _open is None else _open
    _tcgetattr = termios.tcgetattr if _tcgetattr is None else _tcgetattr
    _tcsetattr = termios.tcsetattr if _tcsetattr is None else _tcsetattr
    _read = os.read if _read is None else _read
    _write = os.write if _write is None else _write
    _close = os.close if _close is None else _close
    try:
        fd = _open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
    except OSError:
        raise RuntimeError("A controlling terminal is required for hidden password input") from None

    password = bytearray()
    old_settings = None
    echo_disabled = False
    try:
        old_settings = _tcgetattr(fd)
        new_settings = old_settings[:]
        new_settings[3] &= ~(termios.ECHO | termios.ECHONL)
        echo_disabled = True
        _tcsetattr(fd, termios.TCSAFLUSH, new_settings)
        _write_all(fd, prompt.encode("utf-8"), _write)

        too_long = False
        while True:
            value = _read(fd, 1)
            if not value:
                raise RuntimeError("Password input ended before Enter was pressed")
            if value in (b"\n", b"\r"):
                break
            if not too_long:
                if len(password) < 64:
                    password.extend(value)
                else:
                    _zeroize(password)
                    too_long = True
        _write_all(fd, b"\n", _write)
        if too_long:
            raise ValueError("Wi-Fi password must be at most 64 UTF-8 bytes")
        if not _valid_utf8(password):
            raise ValueError("Wi-Fi password must be valid UTF-8")
        return password
    except BaseException:
        _zeroize(password)
        raise
    finally:
        cleanup_error = None
        try:
            if echo_disabled and old_settings is not None:
                _tcsetattr(fd, termios.TCSADRAIN, old_settings)
        except BaseException as error:
            cleanup_error = error
        try:
            _close(fd)
        except BaseException as error:
            if cleanup_error is None:
                cleanup_error = error
        if cleanup_error is not None:
            _zeroize(password)
            raise cleanup_error


def read_wifi_credentials(input_func=None, password_reader=None) -> tuple[str, bytearray]:
    """Read and validate SSID/password locally; never accept password from argv/env."""
    input_func = input if input_func is None else input_func
    password_reader = read_hidden_password if password_reader is None else password_reader
    ssid = input_func("Test Wi-Fi SSID: ")
    password = password_reader()
    if not isinstance(password, bytearray):
        raise TypeError("Hidden password reader must return a mutable bytearray")
    payload = bytearray()
    try:
        payload = encode_wifi_payload(ssid, password)
        return ssid, password
    except BaseException:
        _zeroize(password)
        raise
    finally:
        _zeroize(payload)


def send_registry_device_identity(port, device_id: str) -> None:
    """Send the operator-supplied immutable Registry UUID for this lab session."""
    if not isinstance(device_id, str) or not DEVICE_UUID_PATTERN.fullmatch(device_id):
        raise ValueError("Device identity must be a canonical lowercase Registry UUID v4")
    frame = bytearray()
    try:
        frame = encode_frame(f"DEVICE|{device_id}")
        port.write(frame)
        port.flush()
    finally:
        _zeroize(frame)


def send_wifi_credentials(port, ssid: str, password: bytearray) -> None:
    payload = bytearray()
    frame = bytearray()
    try:
        payload = encode_wifi_payload(ssid, password)
        frame = encode_frame(payload)
        port.write(frame)
        port.flush()
    finally:
        _zeroize(password)
        _zeroize(payload)
        _zeroize(frame)


def encode_time_payload(unix_seconds: int) -> str:
    if isinstance(unix_seconds, bool) or not isinstance(unix_seconds, int):
        raise ValueError("UTC timestamp must be an integer Unix-seconds value")
    if not LAB_TIME_MIN_UNIX <= unix_seconds < LAB_TIME_MAX_UNIX:
        raise ValueError("UTC timestamp is outside the Lab-safe acceptance window")
    return f"TIME|{unix_seconds:010d}"


def encode_frame(body: str | bytes | bytearray) -> bytearray:
    encoded = bytearray()
    frame = bytearray()
    try:
        try:
            encoded = bytearray(body.encode("ascii") if isinstance(body, str) else body)
            encoded.decode("ascii")
        except (UnicodeDecodeError, UnicodeEncodeError):
            raise ValueError("Serial frame body must be ASCII") from None
        frame.extend(b"SUPA1|")
        frame.extend(encoded)
        frame.append(ord("|"))
        frame.extend(f"{zlib.crc32(encoded) & 0xffffffff:08x}".encode("ascii"))
        if len(frame) > MAX_FRAME_BYTES:
            raise ValueError("Serial frame exceeds the firmware line limit")
        frame.append(ord("\n"))
        return frame
    except BaseException:
        _zeroize(frame)
        raise
    finally:
        _zeroize(encoded)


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


def _safe_firmware_error(line: str) -> tuple[str, int] | None:
    """Return only allowlisted ESP-IDF error labels and numeric codes."""
    # IDF may color the severity prefix. Strip only ANSI SGR sequences; never
    # print an unrecognized serial line because it may contain a payload.
    normalized = re.sub(r"\x1b\[[0-9;]*m", "", line).strip()
    match = _SAFE_FIRMWARE_ERROR.fullmatch(normalized)
    if match is None:
        return None
    return match.group("message"), int(match.group("code"), 16)


def wait_for_status(
    port, expected: str, timeout: float = 60.0, *, allow_wifi_disconnect: bool = False
) -> None:
    deadline = time.monotonic() + timeout
    diagnostics: list[str] = []
    diagnostic_codes: set[int] = set()
    rejection_stages_seen: set[str] = set()
    input_rejected_seen = False
    while time.monotonic() < deadline:
        line = port.readline()
        if not line:
            continue
        status = decode_status(line)
        if status == expected:
            return
        if status == "SUPA1|INPUT_REJECTED":
            if not input_rejected_seen:
                diagnostics.append("firmware reported INPUT_REJECTED")
                input_rejected_seen = True
            continue
        stage_prefix = "SUPA1|REJECTION_STAGE|"
        if status.startswith(stage_prefix):
            stage = status[len(stage_prefix):]
            label = _SAFE_REJECTION_STAGES.get(stage)
            if label is not None and stage not in rejection_stages_seen:
                diagnostics.append(f"rejection stage: {label}")
                rejection_stages_seen.add(stage)
            continue
        safe_error = _safe_firmware_error(status)
        if safe_error is not None:
            message, code = safe_error
            if code not in diagnostic_codes:
                diagnostics.append(f"{message} (ESP-IDF error 0x{code:08x})")
                diagnostic_codes.add(code)
            continue
        if status.startswith("SUPA1|WIFI_DISCONNECTED") and allow_wifi_disconnect:
            continue
        failure = next((prefix for prefix in (
            "SUPA1|WIFI_FAILED", "SUPA1|WIFI_DISCONNECTED",
            "SUPA1|SESSION_FAILED", "SUPA1|SESSION_TIMEOUT",
            "SUPA1|SESSION_WIFI_DISCONNECTED", "SUPA1|DEVICE_ID_TIMEOUT",
        ) if status.startswith(prefix)), None)
        if failure is not None:
            details = f"; diagnostics: {'; '.join(diagnostics)}" if diagnostics else ""
            raise RuntimeError(
                f"Device reported session failure: {failure} while waiting for "
                f"{expected!r}{details}"
            )
    raise TimeoutError(f"Timed out waiting for device status {expected!r}")


def encode_session_end_payload(csr: str) -> bytearray:
    """Bind explicit session termination to the captured public CSR digest."""
    csr_bytes = bytearray()
    encoded_der = bytearray()
    csr_der = bytearray()
    payload = bytearray()
    try:
        csr_bytes = bytearray(csr, "ascii")
        begin = b"-----BEGIN CERTIFICATE REQUEST-----"
        end = b"-----END CERTIFICATE REQUEST-----"
        lines = csr_bytes.splitlines()
        if len(lines) < 3 or lines[0] != begin or lines[-1] != end:
            raise ValueError("CSR PEM markers are invalid")
        for line in lines[1:-1]:
            encoded_der.extend(byte for byte in line if byte not in b" \t\r\n")
        csr_der = bytearray(base64.b64decode(encoded_der, validate=True))
        if not csr_der:
            raise ValueError("CSR DER is empty")
        digest = hashlib.sha256(csr_der).hexdigest().encode("ascii")
        payload.extend(b"END|")
        payload.extend(digest)
        return payload
    except (UnicodeEncodeError, TypeError, ValueError, base64.binascii.Error):
        _zeroize(payload)
        raise ValueError("Captured CSR must be valid ASCII PEM") from None
    finally:
        _zeroize(csr_bytes)
        _zeroize(encoded_der)
        _zeroize(csr_der)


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


def complete_csr_session(port, csr: str, output_path: str) -> Path:
    """Store the public CSR, then explicitly end and await cleanup of its session."""
    output = write_public_csr_outside_repository(output_path, csr)
    wait_for_status(
        port, "SUPA1|CSR_READY", timeout=5, allow_wifi_disconnect=True
    )
    end_payload = encode_session_end_payload(csr)
    end_frame = bytearray()
    try:
        end_frame = encode_frame(end_payload)
        port.write(end_frame)
        port.flush()
    finally:
        _zeroize(end_payload)
        _zeroize(end_frame)
    wait_for_status(
        port, "SUPA1|SESSION_ENDED", timeout=15, allow_wifi_disconnect=True
    )
    return output


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default=os.environ.get("SUPA_SERIAL_PORT"),
                        help="USB-UART device path (or SUPA_SERIAL_PORT)")
    parser.add_argument("--baud", type=int, default=UART_BAUD)
    parser.add_argument("--csr-output", required=True,
                        help="new CSR file path outside the Git working tree")
    parser.add_argument("--device-id", required=True,
                        help="immutable canonical UUID from the Device Registry")
    return parser


def main() -> int:
    parser = build_argument_parser()
    args = parser.parse_args()
    if not args.port:
        parser.error("provide --port or set SUPA_SERIAL_PORT")
    if args.baud != UART_BAUD:
        parser.error("Lab-safe firmware UART baud is fixed at 115200")
    if not DEVICE_UUID_PATTERN.fullmatch(args.device_id):
        parser.error("--device-id must be a canonical lowercase Registry UUID v4")

    try:
        import serial  # type: ignore[import-not-found]
    except ImportError as error:
        raise RuntimeError("Install the pinned host dependency: pyserial==3.5") from error

    with serial.Serial(args.port, args.baud, timeout=0.25, write_timeout=2) as port:
        print("Waiting for SUPA Lab-safe USB-UART firmware...")
        wait_for_ready(port, timeout=30)
        print("Device ready. Physical USB-UART access is the Lab-safe trust boundary.")
        send_registry_device_identity(port, args.device_id)
        wait_for_status(port, "SUPA1|DEVICE_ID_ACCEPTED", timeout=10)
        ssid, password = read_wifi_credentials()
        send_wifi_credentials(port, ssid, password)
        wait_for_status(port, "SUPA1|WIFI_ACCEPTED")
        wait_for_status(port, "SUPA1|WIFI_CONNECTED", timeout=60)

        now = datetime.now(UTC)
        print(f"Operator laptop UTC: {now.isoformat(timespec='seconds')}")
        print("Confirm the laptop clock is synchronized (NTP or equivalent).")
        if input("Type SYNC to authorize this UTC time for this boot: ").strip() != "SYNC":
            raise RuntimeError("Operator did not confirm the laptop clock")
        time_payload = bytearray(encode_time_payload(int(time.time())), "ascii")
        time_frame = bytearray()
        try:
            time_frame = encode_frame(time_payload)
            port.write(time_frame)
            port.flush()
        finally:
            _zeroize(time_payload)
            _zeroize(time_frame)
        wait_for_status(port, "SUPA1|TIME_ACCEPTED")
        csr = receive_csr(port)
        output = complete_csr_session(port, csr, args.csr_output)
        print(f"Public firmware CSR captured: {output}")
        print("Lab-safe firmware session ended and requested best-effort cleanup.")
        print("The CSR-only session ended; firmware best-effort cleared its application-owned private key and CSR buffers before restart.")
        print("No private key was exported; this session cannot be resumed for certificate installation or mTLS.")
        print("The helper did not save Wi-Fi credentials to a file.")
        print("Firmware RAM/driver cleanup and PHY/system persistence are not guaranteed by this message.")
        return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, TimeoutError, ValueError) as error:
        print(f"LAB USB-UART PROVISIONING FAILED: {error}", file=sys.stderr)
        raise SystemExit(1) from None
