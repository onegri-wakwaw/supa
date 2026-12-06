#!/usr/bin/env python3
"""Fail the lab build if ESP32 bootloader headroom falls below the guard band."""

import argparse
import sys
from pathlib import Path

ESP32_BOOTLOADER_LIMIT = 0x7000
MINIMUM_MARGIN = 0x100


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--build-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "build",
        help="ESP-IDF build directory (default: this component's build/)",
    )
    args = parser.parse_args()

    image = args.build_dir / "bootloader" / "bootloader.bin"
    if not image.is_file():
        parser.error(f"bootloader binary not found: {image}; run idf.py build first")
    size = image.stat().st_size
    margin = ESP32_BOOTLOADER_LIMIT - size
    print(f"ESP32 bootloader: {size:#x} bytes; headroom: {margin:#x} bytes")
    if margin < MINIMUM_MARGIN:
        print(
            f"FAIL: headroom is below the {MINIMUM_MARGIN:#x}-byte minimum; "
            "reduce/rework the bootloader before accepting this build.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
