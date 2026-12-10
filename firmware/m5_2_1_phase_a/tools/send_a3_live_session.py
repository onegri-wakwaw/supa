#!/usr/bin/env python3
"""Run the isolated A3 live certificate session over a physically attached USB-UART port.

This is intentionally a separate helper from send_lab_wifi.py: the A1 CSR-only
semantics stay unchanged. The helper never creates or accepts a private key,
never writes the enrollment token to disk, and sends only public certificate
material to the ESP32. It is Lab-safe tooling, not a production provisioning
client.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zlib
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from validate_lab_certificate import validate_lab_certificate_chain

from send_lab_wifi import (
    DEVICE_UUID_PATTERN,
    UART_BAUD,
    _write_all,
    _zeroize,
    encode_time_payload,
    receive_csr,
    send_registry_device_identity,
    send_wifi_credentials,
    read_wifi_credentials,
    wait_for_ready,
    wait_for_status,
)

MAX_A3_FRAME_BYTES = 4096
MAX_CERTIFICATE_B64 = 1536
MAX_CHAIN_CERTIFICATES = 2
MAX_API_RESPONSE_BYTES = 128 * 1024
MAX_ENROLLMENT_TOKEN_BYTES = 256
TOKEN_PREFIX = "supa1."

A3_SUCCESS_STATUSES = (
    "SUPA1|CERT_VALIDATED",
    "SUPA1|MQTT_CONNECTED",
    "SUPA1|MQTT_OWN_SUB_OK",
    "SUPA1|MQTT_CROSS_DEVICE_SUB_DENIED",
    "SUPA1|MQTT_CROSS_TENANT_SUB_DENIED",
    "SUPA1|MQTT_OWN_PUB_OK",
    "SUPA1|MQTT_CROSS_DEVICE_PUB_DENIED",
    "SUPA1|MQTT_CROSS_TENANT_PUB_DENIED",
    "SUPA1|MQTT_TEST_OK",
)


class IssuanceError(RuntimeError):
    """The host could not obtain a definitive public certificate chain."""


def write_public_csr(path: str | Path, csr_pem: bytes) -> Path:
    """Persist public CSR evidence once, outside the repository, with restrictive mode."""
    candidate = Path(path).expanduser()
    parent = candidate.parent.resolve()
    repository_root = Path(__file__).resolve().parents[3]
    try:
        parent.relative_to(repository_root)
    except ValueError:
        pass
    else:
        raise ValueError("CSR evidence path must be outside the Git working tree")
    parent.mkdir(parents=True, exist_ok=True)
    destination = parent / candidate.name
    if not isinstance(csr_pem, bytes) or not csr_pem.startswith(
        b"-----BEGIN CERTIFICATE REQUEST-----"
    ):
        raise ValueError("CSR evidence must be a PEM-encoded public certificate request")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(destination, flags, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(csr_pem)
            output.flush()
            os.fsync(output.fileno())
    except BaseException:
        try:
            destination.unlink()
        except OSError:
            pass
        raise
    return destination


def write_public_material(directory: str | Path, certificate_pem: bytes,
                         chain_pem: Sequence[bytes]) -> tuple[Path, Path]:
    """Persist issued public leaf/chain material once, outside the Git tree."""
    destination = Path(directory).expanduser()
    parent = destination.parent.resolve()
    repository_root = Path(__file__).resolve().parents[3]
    try:
        parent.relative_to(repository_root)
    except ValueError:
        pass
    else:
        raise ValueError("public certificate material directory must be outside the Git working tree")
    if not certificate_pem.startswith(b"-----BEGIN CERTIFICATE-----"):
        raise ValueError("issued leaf must be a public PEM certificate")
    if not chain_pem or any(not item.startswith(b"-----BEGIN CERTIFICATE-----") for item in chain_pem):
        raise ValueError("issued chain must contain public PEM certificates")
    if b"PRIVATE KEY-----" in certificate_pem or any(b"PRIVATE KEY-----" in item for item in chain_pem):
        raise ValueError("private key material is forbidden in certificate evidence")
    parent.mkdir(parents=True, exist_ok=True)
    destination = parent / destination.name
    destination.mkdir(mode=0o700)
    leaf_path = destination / "device-leaf.pem"
    chain_path = destination / "device-chain.pem"
    chain_bundle = b"".join(item.rstrip() + b"\n" for item in chain_pem)
    written: list[Path] = []
    try:
        for path, content in ((leaf_path, certificate_pem), (chain_path, chain_bundle)):
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            descriptor = os.open(path, flags, 0o600)
            with os.fdopen(descriptor, "wb") as output:
                output.write(content)
                output.flush()
                os.fsync(output.fileno())
            written.append(path)
    except BaseException:
        for path in written:
            try:
                path.unlink()
            except OSError:
                pass
        try:
            destination.rmdir()
        except OSError:
            pass
        raise
    return leaf_path, chain_path


def read_hidden_enrollment_token(
    prompt: str = "One-time enrollment token (hidden): ",
    *,
    _open=None,
    _tcgetattr=None,
    _tcsetattr=None,
    _read=None,
    _write=None,
    _close=None,
) -> bytearray:
    """Read a one-time token from the controlling TTY with echo disabled."""
    import termios

    _open = os.open if _open is None else _open
    _tcgetattr = termios.tcgetattr if _tcgetattr is None else _tcgetattr
    _tcsetattr = termios.tcsetattr if _tcsetattr is None else _tcsetattr
    _read = os.read if _read is None else _read
    _write = os.write if _write is None else _write
    _close = os.close if _close is None else _close
    try:
        fd = _open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
    except OSError:
        raise RuntimeError(
            "A controlling terminal is required for hidden enrollment-token input"
        ) from None

    token = bytearray()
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
                raise RuntimeError("Enrollment-token input ended before Enter was pressed")
            if value in (b"\n", b"\r"):
                break
            if not too_long:
                if len(token) < MAX_ENROLLMENT_TOKEN_BYTES:
                    token.extend(value)
                else:
                    _zeroize(token)
                    too_long = True
        _write_all(fd, b"\n", _write)
        if too_long:
            raise ValueError("Enrollment token exceeds 256 bytes")
        return token
    except BaseException:
        _zeroize(token)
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
            _zeroize(token)
            raise cleanup_error


def validate_api_base_url(value: str) -> str:
    parsed = urllib.parse.urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("API base URL must be a credential-free HTTPS URL")
    return value.rstrip("/")


def encode_a3_frame(body: str | bytes | bytearray) -> bytearray:
    """Encode one bounded SUPA1 frame; unlike A1, certificate frames exceed 256 bytes."""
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
        if len(frame) > MAX_A3_FRAME_BYTES:
            raise ValueError("Serial frame exceeds the A3 firmware line limit")
        frame.append(ord("\n"))
        return frame
    except BaseException:
        _zeroize(frame)
        raise
    finally:
        _zeroize(encoded)


def _der_b64(certificate_pem: bytes, label: str) -> tuple[bytes, str]:
    try:
        certificate = x509.load_pem_x509_certificate(certificate_pem)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{label} is not a valid PEM certificate") from error
    der = certificate.public_bytes(serialization.Encoding.DER)
    encoded = base64.b64encode(der).decode("ascii")
    if len(encoded) > MAX_CERTIFICATE_B64:
        raise ValueError(f"{label} exceeds the bounded A3 certificate frame")
    return der, encoded


def build_a3_material_frames(
    *,
    certificate_pem: bytes,
    chain_pem: Sequence[bytes],
    broker_ca_pem: bytes,
    broker_host: str,
    broker_port: int,
    broker_server_name: str,
    tenant_id: str,
    peer_device_id: str,
    other_tenant_id: str,
) -> tuple[list[str], str]:
    """Return ordered A3 frames and the digest the device must confirm."""
    if isinstance(chain_pem, (bytes, bytearray)) or not 1 <= len(chain_pem) <= MAX_CHAIN_CERTIFICATES + 1:
        raise ValueError("chain must contain one root and at most two intermediates")
    for value, label in (
        (tenant_id, "tenant id"),
        (peer_device_id, "peer device id"),
        (other_tenant_id, "other tenant id"),
    ):
        if not isinstance(value, str) or not DEVICE_UUID_PATTERN.fullmatch(value):
            raise ValueError(f"{label} must be a canonical lowercase UUID v4")
    if not re.fullmatch(r"[A-Za-z0-9.-]{1,63}", broker_host) or not re.fullmatch(
        r"[A-Za-z0-9.-]{1,63}", broker_server_name
    ):
        raise ValueError("broker host and server name must be bounded DNS names")
    if not 1 <= broker_port <= 65535:
        raise ValueError("broker port must be between 1 and 65535")

    leaf_der, leaf_b64 = _der_b64(certificate_pem, "device certificate")
    chain_ders = [_der_b64(item, "CA certificate")[0] for item in chain_pem]
    chain_b64 = [base64.b64encode(item).decode("ascii") for item in chain_ders]
    broker_der, broker_b64 = _der_b64(broker_ca_pem, "broker CA certificate")
    if any(len(item) > MAX_CERTIFICATE_B64 for item in chain_b64):
        raise ValueError("CA certificate exceeds the bounded A3 certificate frame")

    intermediates = chain_b64[:-1]
    root_b64 = chain_b64[-1]
    frames = [f"CERT|LEAF|{leaf_b64}"]
    frames.extend(f"CERT|CHAIN|{item}" for item in intermediates)
    frames.append(f"CERT|ROOT|{root_b64}")
    frames.append(f"CERT|BROKER|{broker_b64}")
    frames.append(f"BROKER|{broker_host}|{broker_port}|{broker_server_name}")
    frames.append(f"TOPICS|{tenant_id}|{peer_device_id}|{other_tenant_id}")
    digest = hashlib.sha256(
        b"".join([leaf_der, *chain_ders, broker_der])
    ).hexdigest()
    frames.append(f"COMMIT|{digest}")
    return frames, digest


def _open_api_request(
    *,
    request: urllib.request.Request,
    ca_file: Path,
    timeout: float,
    urlopen: Callable,
):
    context = ssl.create_default_context(cafile=str(ca_file))
    if urlopen is urllib.request.urlopen:
        # The A3 API is a private lab endpoint. Never send its capability token
        # through ambient HTTP(S)_PROXY settings or a third-party proxy.
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPSHandler(context=context),
        )
        return opener.open(request, timeout=timeout)
    return urlopen(request, timeout=timeout, context=context)


def _read_bounded_json(response) -> dict:
    raw = response.read(MAX_API_RESPONSE_BYTES + 1)
    if len(raw) > MAX_API_RESPONSE_BYTES:
        raise IssuanceError("Enrollment API response exceeded the configured bound")
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise IssuanceError("Enrollment API returned malformed JSON") from error
    if not isinstance(payload, dict):
        raise IssuanceError("Enrollment API returned a non-object response")
    return payload


def submit_device_csr(
    *,
    api_base_url: str,
    ca_file: Path,
    token: str,
    csr_pem: bytes,
    idempotency_key: str,
    correlation_id: uuid.UUID,
    timeout: float = 20.0,
    urlopen: Callable = urllib.request.urlopen,
) -> dict:
    """Submit exactly once; ambiguous failures are not retried by this helper."""
    api_base_url = validate_api_base_url(api_base_url)
    if not idempotency_key or len(idempotency_key) > 160:
        raise ValueError("idempotency key must be 1..160 characters")
    body = json.dumps(
        {"enrollment_token": token, "csr_pem": csr_pem.decode("ascii")},
        separators=(",", ":"),
    ).encode("utf-8")
    request = urllib.request.Request(
        f"{api_base_url}/api/v1/device-enrollment/submissions/",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Idempotency-Key": idempotency_key,
            "X-Correlation-ID": str(correlation_id),
        },
        method="POST",
    )
    try:
        with _open_api_request(
            request=request, ca_file=ca_file, timeout=timeout, urlopen=urlopen
        ) as response:
            if response.status not in (200, 201, 202):
                raise IssuanceError(f"Enrollment API rejected the CSR (HTTP {response.status})")
            payload = _read_bounded_json(response)
    except urllib.error.HTTPError as error:
        raise IssuanceError(
            f"Enrollment API rejected the CSR (HTTP {error.code}); do not blindly resubmit"
        ) from None
    except urllib.error.URLError as error:
        raise IssuanceError(
            "Enrollment submission outcome is unknown; reconcile before retrying"
        ) from error

    try:
        uuid.UUID(str(payload["intent_id"]))
    except (KeyError, TypeError, ValueError) as error:
        raise IssuanceError("Enrollment API returned no stable intent id") from error
    if payload.get("csr_sha256") != hashlib.sha256(csr_pem).hexdigest():
        raise IssuanceError("Enrollment API returned a different CSR digest")
    return payload


def fetch_device_certificate_chain(
    *,
    api_base_url: str,
    ca_file: Path,
    token: str,
    intent_id: str,
    expected_device_id: str | None = None,
    timeout: float = 20.0,
    urlopen: Callable = urllib.request.urlopen,
) -> dict:
    """Fetch only the definitive public chain for one token-bound intent."""
    api_base_url = validate_api_base_url(api_base_url)
    body = json.dumps({"enrollment_token": token}, separators=(",", ":")).encode("utf-8")
    request = urllib.request.Request(
        f"{api_base_url}/api/v1/device-enrollment/submissions/{intent_id}/certificate-chain/",
        data=body,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with _open_api_request(
            request=request, ca_file=ca_file, timeout=timeout, urlopen=urlopen
        ) as response:
            if response.status != 200:
                raise IssuanceError(f"Certificate chain is not available (HTTP {response.status})")
            payload = _read_bounded_json(response)
    except urllib.error.HTTPError:
        raise
    except urllib.error.URLError as error:
        raise IssuanceError("Certificate chain request failed") from error

    if str(payload.get("intent_id")) != str(intent_id):
        raise IssuanceError("Certificate chain response is for a different intent")
    response_device_id = str(payload.get("device_id"))
    try:
        uuid.UUID(response_device_id)
    except (TypeError, ValueError) as error:
        raise IssuanceError("Certificate chain response has no valid device id") from error
    if expected_device_id is not None and response_device_id != expected_device_id:
        raise IssuanceError("Certificate chain response is for a different Registry device")
    certificate_pem = payload.get("certificate_pem")
    chain_pem = payload.get("chain_pem")
    if not isinstance(certificate_pem, str) or not isinstance(chain_pem, list):
        raise IssuanceError("Certificate chain response is malformed")
    if not 1 <= len(chain_pem) <= MAX_CHAIN_CERTIFICATES + 1 or any(
        not isinstance(item, str) for item in chain_pem
    ):
        raise IssuanceError("Certificate chain response has an invalid certificate count")
    try:
        certificate_bytes = certificate_pem.encode("ascii")
        chain_bytes = [item.encode("ascii") for item in chain_pem]
    except UnicodeEncodeError as error:
        raise IssuanceError("Certificate chain response is not ASCII PEM") from error
    if len(certificate_bytes) > 128 * 1024 or sum(map(len, chain_bytes)) > 256 * 1024:
        raise IssuanceError("Certificate chain response exceeds the configured bound")
    leaf = x509.load_pem_x509_certificate(certificate_bytes)
    actual_fingerprint = leaf.fingerprint(hashes.SHA256()).hex()
    if payload.get("certificate_fingerprint") != actual_fingerprint:
        raise IssuanceError("Certificate chain fingerprint does not match the leaf")
    return {
        "intent_id": str(payload["intent_id"]),
        "device_id": str(payload["device_id"]),
        "certificate_pem": certificate_bytes,
        "chain_pem": chain_bytes,
        "certificate_fingerprint": actual_fingerprint,
    }


def poll_device_certificate_chain(
    *,
    api_base_url: str,
    ca_file: Path,
    token: str,
    intent_id: str,
    expected_device_id: str | None = None,
    timeout: float = 120.0,
    interval: float = 2.0,
    urlopen: Callable = urllib.request.urlopen,
    sleep: Callable[[float], None] = time.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> dict:
    """Poll the same durable intent; never resubmit the CSR."""
    if timeout <= 0 or interval <= 0:
        raise ValueError("poll timeout and interval must be positive")
    deadline = monotonic() + timeout
    while True:
        try:
            return fetch_device_certificate_chain(
                api_base_url=api_base_url,
                ca_file=ca_file,
                token=token,
                intent_id=intent_id,
                expected_device_id=expected_device_id,
                urlopen=urlopen,
            )
        except urllib.error.HTTPError as error:
            if error.code == 404:
                raise IssuanceError("Issuance intent is unavailable for this token") from None
            if error.code not in (403, 409, 425, 429, 500, 502, 503, 504):
                raise IssuanceError(
                    f"Certificate chain lookup failed definitively (HTTP {error.code})"
                ) from None
        if monotonic() >= deadline:
            raise IssuanceError("Timed out waiting for the durable issuance intent to bind")
        sleep(interval)


def send_a3_session_frames(
    port,
    *,
    frames: Sequence[str],
    wait_status: Callable[..., None] = wait_for_status,
    success_statuses: Sequence[str] = A3_SUCCESS_STATUSES,
) -> None:
    for body in frames:
        frame = encode_a3_frame(body)
        try:
            port.write(frame)
            port.flush()
        finally:
            _zeroize(frame)
    for status in success_statuses:
        wait_status(port, status, timeout=60)


def _load_pem_file(path: Path, label: str) -> bytes:
    try:
        data = path.read_bytes()
    except OSError as error:
        raise ValueError(f"Could not read {label}: {error}") from error
    if not data or b"PRIVATE KEY" in data:
        raise ValueError(f"{label} must contain only public certificate material")
    return data


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default=os.environ.get("SUPA_SERIAL_PORT"),
                        help="USB-UART device path (or SUPA_SERIAL_PORT)")
    parser.add_argument("--baud", type=int, default=UART_BAUD)
    parser.add_argument("--device-id", required=True,
                        help="immutable canonical UUID from the Device Registry")
    parser.add_argument("--identity-probe-only", action="store_true",
                        help="send one Registry identity frame and stop before Wi-Fi or enrollment")
    parser.add_argument("--csr-output",
                        help="new public CSR path outside the Git working tree")
    parser.add_argument("--root", type=Path,
                        help="pinned device CA root certificate (PEM)")
    parser.add_argument("--broker-ca", type=Path,
                        help="pinned isolated Mosquitto CA certificate (PEM)")
    parser.add_argument("--broker-host")
    parser.add_argument("--broker-port", type=int, default=18883,
                        help="MQTT broker port (physical A3 broker is 18883 over TLS/mTLS)")
    parser.add_argument("--broker-server-name")
    parser.add_argument("--tenant-id")
    parser.add_argument("--peer-device-id",
                        help="different device used for the denied cross-device check")
    parser.add_argument("--other-tenant-id",
                        help="different tenant used for the denied cross-tenant check")
    parser.add_argument("--api-base-url",
                        help="isolated A2 API base URL; enables token-mediated issuance")
    parser.add_argument("--api-ca-file", type=Path,
                        help="trusted CA file for the isolated A2 API HTTPS listener")
    parser.add_argument("--intent-timeout", type=float, default=120.0)
    parser.add_argument("--public-material-dir", type=Path,
                        help="write issued public leaf/chain here for the physical broker bind step")
    parser.add_argument("--wait-for-broker", action="store_true",
                        help="pause after issuance until the operator binds the live Registry fingerprint and broker ACL")
    source = parser.add_mutually_exclusive_group(required=False)
    source.add_argument("--certificate", type=Path,
                        help="already issued leaf certificate (offline bundle mode)")
    source.add_argument("--chain", action="append", type=Path,
                        help="ordered CA chain, repeatable, root last (offline bundle mode)")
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

    if args.identity_probe_only:
        incompatible_options = (
            ("--csr-output", args.csr_output),
            ("--root", args.root),
            ("--broker-ca", args.broker_ca),
            ("--broker-host", args.broker_host),
            ("--broker-server-name", args.broker_server_name),
            ("--tenant-id", args.tenant_id),
            ("--peer-device-id", args.peer_device_id),
            ("--other-tenant-id", args.other_tenant_id),
            ("--api-base-url", args.api_base_url),
            ("--api-ca-file", args.api_ca_file),
            ("--certificate", args.certificate),
            ("--chain", args.chain),
            ("--public-material-dir", args.public_material_dir),
            ("--wait-for-broker", args.wait_for_broker),
        )
        conflicts = [option for option, value in incompatible_options if value]
        if conflicts:
            parser.error(
                "--identity-probe-only cannot be combined with enrollment options: "
                + ", ".join(conflicts)
            )
        try:
            import serial  # type: ignore[import-not-found]
        except ImportError as error:
            raise RuntimeError("Install the pinned host dependency: pyserial==3.5") from error
        with serial.Serial(args.port, args.baud, timeout=0.25, write_timeout=2) as port:
            print("Identity probe: waiting for SUPA1|READY|LAB_SERIAL_ONLY...")
            try:
                wait_for_ready(port, timeout=30)
                print("Firmware ready; sending one Registry DEVICE identity frame.")
                send_registry_device_identity(port, args.device_id)
                wait_for_status(port, "SUPA1|DEVICE_ID_ACCEPTED", timeout=10)
            except (RuntimeError, TimeoutError) as error:
                print(f"Identity probe failed: {error}", file=sys.stderr)
                return 1
            print("SUPA1|DEVICE_ID_ACCEPTED; identity probe complete.")
            return 0

    for option, value in (
        ("--csr-output", args.csr_output),
        ("--root", args.root),
        ("--broker-ca", args.broker_ca),
        ("--broker-host", args.broker_host),
        ("--broker-server-name", args.broker_server_name),
        ("--tenant-id", args.tenant_id),
        ("--peer-device-id", args.peer_device_id),
        ("--other-tenant-id", args.other_tenant_id),
    ):
        if value is None:
            parser.error(f"{option} is required unless --identity-probe-only is used")

    for label, value in (
        ("--tenant-id", args.tenant_id),
        ("--peer-device-id", args.peer_device_id),
        ("--other-tenant-id", args.other_tenant_id),
    ):
        if not DEVICE_UUID_PATTERN.fullmatch(value):
            parser.error(f"{label} must be a canonical lowercase UUID v4")
    if args.wait_for_broker and (not args.api_base_url or not args.public_material_dir):
        parser.error("--wait-for-broker requires API issuance and --public-material-dir")
    if args.public_material_dir and not args.api_base_url:
        parser.error("--public-material-dir is available only with API issuance mode")
    if args.api_base_url:
        try:
            validate_api_base_url(args.api_base_url)
        except ValueError as error:
            parser.error(str(error))
        if not args.api_ca_file or not args.api_ca_file.is_file():
            parser.error("--api-base-url requires --api-ca-file")
        if args.certificate or args.chain:
            parser.error("choose API issuance or an offline --certificate/--chain bundle, not both")
    else:
        if not args.certificate or not args.chain:
            parser.error("offline mode requires --certificate and ordered --chain files")

    try:
        import serial  # type: ignore[import-not-found]
    except ImportError as error:
        raise RuntimeError("Install the pinned host dependency: pyserial==3.5") from error

    token = bytearray()
    try:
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
                time_frame = encode_a3_frame(time_payload)
                port.write(time_frame)
                port.flush()
            finally:
                _zeroize(time_payload)
                _zeroize(time_frame)
            wait_for_status(port, "SUPA1|TIME_ACCEPTED")
            csr = receive_csr(port)
            csr_pem = csr.encode("ascii")
            csr_evidence_path = write_public_csr(args.csr_output, csr_pem)
            print(
                "Public CSR evidence saved: "
                f"{csr_evidence_path} "
                f"(SHA-256 {hashlib.sha256(csr_pem).hexdigest()})"
            )

            if args.api_base_url:
                token = read_hidden_enrollment_token()
                try:
                    token_text = token.decode("ascii")
                except UnicodeDecodeError as error:
                    raise ValueError("Enrollment token must be ASCII") from error
                if not token_text.startswith(TOKEN_PREFIX):
                    raise ValueError("Enrollment token has an unexpected format")
                submitted = submit_device_csr(
                    api_base_url=args.api_base_url,
                    ca_file=args.api_ca_file,
                    token=token_text,
                    csr_pem=csr_pem,
                    idempotency_key="a3-" + hashlib.sha256(csr_pem).hexdigest(),
                    correlation_id=uuid.uuid4(),
                )
                print(f"Durable issuance intent: {submitted['intent_id']}")
                material = poll_device_certificate_chain(
                    api_base_url=args.api_base_url,
                    ca_file=args.api_ca_file,
                    token=token_text,
                    intent_id=str(submitted["intent_id"]),
                    expected_device_id=args.device_id,
                    timeout=args.intent_timeout,
                )
            else:
                material = {
                    "device_id": args.device_id,
                    "certificate_pem": _load_pem_file(args.certificate, "device certificate"),
                    "chain_pem": [_load_pem_file(path, "CA chain certificate") for path in args.chain],
                }

            if material["device_id"] != args.device_id:
                raise ValueError("Issued certificate is bound to a different Registry device")
            chain = material["chain_pem"]
            root_pem = _load_pem_file(args.root, "pinned root")
            chain_root = x509.load_pem_x509_certificate(chain[-1])
            pinned_root = x509.load_pem_x509_certificate(root_pem)
            if chain_root.fingerprint(hashes.SHA256()) != pinned_root.fingerprint(hashes.SHA256()):
                raise ValueError("Issued chain does not terminate at the pinned device root")
            validate_lab_certificate_chain(
                csr_pem,
                material["certificate_pem"],
                chain,
                args.device_id,
            )
            print("Issued chain, device identity, CSR key binding, and client profile validated.")
            if args.public_material_dir:
                leaf_path, chain_path = write_public_material(
                    args.public_material_dir,
                    material["certificate_pem"],
                    chain,
                )
                print(f"Public leaf certificate: {leaf_path}")
                print(f"Public CA chain bundle: {chain_path}")
                print(f"Device certificate SHA-256: {material['certificate_fingerprint']}")
            if args.wait_for_broker:
                print(
                    "The ESP32 retains its generated private key in RAM while this process waits. "
                    "Run physical.sh bind in another terminal using the public leaf/chain paths above."
                )
                input("After physical.sh bind reports success, press Enter to continue to ESP32 mTLS: ")

            frames, digest = build_a3_material_frames(
                certificate_pem=material["certificate_pem"],
                chain_pem=chain,
                broker_ca_pem=_load_pem_file(args.broker_ca, "broker CA"),
                broker_host=args.broker_host,
                broker_port=args.broker_port,
                broker_server_name=args.broker_server_name,
                tenant_id=args.tenant_id,
                peer_device_id=args.peer_device_id,
                other_tenant_id=args.other_tenant_id,
            )
            print(f"Sending public session material with SHA-256 digest {digest}.")
            send_a3_session_frames(port, frames=frames)
            print("ESP32 validated the chain and RAM key pair, then completed the isolated mTLS test.")
            print("Allowed own publish/subscribe and denied cross-device/cross-tenant cases were reported.")
            print("The firmware session then ended and requested best-effort cleanup of application buffers.")
            print("This host result is not physical-hardware evidence unless run on a real board.")
            return 0
    finally:
        _zeroize(token)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, TimeoutError, ValueError) as error:
        print(f"A3 LIVE SESSION FAILED: {error}", file=sys.stderr)
        raise SystemExit(1) from None
