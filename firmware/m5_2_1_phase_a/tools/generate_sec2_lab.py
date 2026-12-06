#!/usr/bin/env python3
"""Generate a unique, test-only ESP-IDF Security 2 credential set for one device."""

import argparse
import importlib.util
import json
import os
import secrets
import sys
from pathlib import Path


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

    username = "supa-m521"
    password = secrets.token_urlsafe(32)
    # Espressif's long_to_bytes strips leading zeroes from the salt. Re-roll rare
    # shorter encodings so the exact 16-byte salt matches the firmware contract.
    for _ in range(32):
        salt, verifier = generate_salt_and_verifier(username, password, len_s=16)
        if len(salt) == 16:
            break
    else:
        parser.error("could not generate a 16-byte salt")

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
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    created: list[Path] = []
    try:
        for destination, writer, append_newline in (
            (output, lambda f: json.dump(payload, f, indent=2), True),
            (bootstrap_output, lambda f: f.write(f"salt={salt.hex()} verifier={verifier.hex()}\n"), False),
        ):
            fd = os.open(destination, flags, 0o600)
            created.append(destination)
            with os.fdopen(fd, "w", encoding="utf-8") as secret_file:
                writer(secret_file)
                if append_newline:
                    secret_file.write("\n")
                secret_file.flush()
                os.fsync(secret_file.fileno())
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
