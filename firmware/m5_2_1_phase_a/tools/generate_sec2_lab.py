#!/usr/bin/env python3
"""Generate a unique, test-only ESP-IDF Security 2 credential set for one device."""

import argparse
import importlib.util
import json
import os
import secrets
import sys
from pathlib import Path

SALT_LENGTH = 16
VERIFIER_LENGTH = 384


def validate_srp_material(salt: bytes, verifier: bytes) -> None:
    if len(salt) != SALT_LENGTH:
        raise ValueError(f"Security 2 salt must be {SALT_LENGTH} bytes")
    if len(verifier) != VERIFIER_LENGTH:
        raise ValueError(f"Security 2 verifier must be {VERIFIER_LENGTH} bytes")


def format_uart_line(salt: bytes, verifier: bytes) -> str:
    validate_srp_material(salt, verifier)
    return f"salt={salt.hex()} verifier={verifier.hex()}\n"


def write_private_file(path: Path, content: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as secret_file:
        secret_file.write(content)
        secret_file.flush()
        os.fsync(secret_file.fileno())



def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="new local JSON file (created mode 0600) to keep the per-device lab PoP",
    )
    parser.add_argument(
        "--bootstrap-output",
        required=True,
        type=Path,
        help="new local text file (created mode 0600) for the UART salt/verifier input",
    )
    parser.add_argument(
        "--username",
        default="supa-m521",
        help="Security 2 SRP username bound into the verifier; must match the client",
    )
    args = parser.parse_args()

    tool_dir = Path(__file__).resolve().parents[1] / "managed_components" / "espressif__network_provisioning" / "tool" / "esp_prov"
    if not (tool_dir / "security" / "srp6a.py").is_file():
        parser.error("ESP-IDF dependencies are missing; run idf.py build first")
    if "IDF_PATH" not in os.environ:
        parser.error("activate ESP-IDF first (IDF_PATH must point to an ESP-IDF checkout)")
    sys.path.insert(0, str(tool_dir))
    srp_module = tool_dir / "security" / "srp6a.py"
    spec = importlib.util.spec_from_file_location("supa_lab_srp6a", srp_module)
    if spec is None or spec.loader is None:
        parser.error("could not load Espressif's SRP6a implementation")
    srp6a = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(srp6a)
    generate_salt_and_verifier = srp6a.generate_salt_and_verifier

    username = args.username
    password = secrets.token_urlsafe(32)
    # Espressif's long_to_bytes strips leading zeroes, so either the salt or the
    # verifier can come back one byte short. Re-roll until both match the exact
    # lengths the firmware expects.
    for _ in range(32):
        salt, verifier = generate_salt_and_verifier(username, password, len_s=16)
        if len(salt) == SALT_LENGTH and len(verifier) == VERIFIER_LENGTH:
            break
    else:
        parser.error("could not generate Security 2 material with expected lengths")

    try:
        validate_srp_material(salt, verifier)
    except ValueError as error:
        parser.error(str(error))

    output = args.output.expanduser()
    bootstrap_output = args.bootstrap_output.expanduser()
    if output.absolute() == bootstrap_output.absolute():
        parser.error("--output and --bootstrap-output must be different files")
    payload = {
        "scope": "test-only; one device; do not reuse or ship",
        "username": username,
        "pop": password,
        "salt_hex": salt.hex(),
        "verifier_hex": verifier.hex(),
    }
    created: list[Path] = []
    try:
        write_private_file(output, json.dumps(payload, indent=2) + "\n")
        created.append(output)
        write_private_file(bootstrap_output, format_uart_line(salt, verifier))
        created.append(bootstrap_output)
    except Exception:
        for destination in created:
            try:
                destination.unlink()
            except OSError:
                pass
        raise

    print(
        f"Per-device PoP saved in {output} (mode 0600); do not reuse it.",
        file=sys.stderr,
    )
    print(
        f"One-device UART bootstrap line saved in {bootstrap_output} (mode 0600).",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
