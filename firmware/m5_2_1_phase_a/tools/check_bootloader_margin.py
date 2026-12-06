#!/usr/bin/env python3
"""Fail the lab build if ESP32 bootloader headroom falls below the guard band."""

import argparse
import os
import sys
from pathlib import Path

ESP32_BOOTLOADER_LIMIT = 0x7000
MINIMUM_MARGIN = 0x100
APP_PARTITION_LIMIT = 0x200000


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--build-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "build",
        help="ESP-IDF build directory (default: this component's build/)",
    )
    parser.add_argument("--app-image", type=Path, default=None, help="application binary (default: build/supa_m521_phase_a.bin)")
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
    app_image = args.app_image or (args.build_dir / "supa_m521_phase_a.bin")
    if not app_image.is_file():
        print(f"FAIL: application binary not found: {app_image}", file=sys.stderr)
        return 1
    app_size = app_image.stat().st_size
    app_margin = APP_PARTITION_LIMIT - app_size
    print(
        f"ESP32 application: {app_size:#x} bytes; factory partition: "
        f"{APP_PARTITION_LIMIT:#x} bytes; headroom: {app_margin:#x} bytes"
    )
    if app_margin < 0:
        print("FAIL: application image exceeds the factory partition", file=sys.stderr)
        return 1

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as summary:
            summary.write("### ESP32 firmware size report\\n\\n")
            summary.write("| Artifact | Size | Limit | Headroom |\\n")
            summary.write("|---|---:|---:|---:|\\n")
            summary.write(f"| Bootloader | `{size:#x}` | `{ESP32_BOOTLOADER_LIMIT:#x}` | `{margin:#x}` |\\n")
            summary.write(f"| Application | `{app_size:#x}` | `{APP_PARTITION_LIMIT:#x}` | `{app_margin:#x}` |\\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
