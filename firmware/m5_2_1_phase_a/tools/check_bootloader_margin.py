#!/usr/bin/env python3
"""Check ESP32 image fit using the active sdkconfig and partition CSV."""
import argparse
import csv
import os
import re
import sys
from pathlib import Path

MINIMUM_MARGIN = 0x100

def read_sdkconfig(path: Path) -> dict[str, str]:
    if not path.is_file():
        raise ValueError(f"sdkconfig not found: {path}; run idf.py set-target/build first")
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^(CONFIG_[A-Z0-9_]+)=(.*)$", line)
        if match:
            values[match.group(1)] = match.group(2).strip().strip('"')
    return values

def parse_size(value: str) -> int:
    token = value.strip().upper()
    multiplier = 1
    if token.endswith("K"):
        multiplier, token = 1024, token[:-1]
    elif token.endswith("M"):
        multiplier, token = 1024 * 1024, token[:-1]
    return int(token, 0) * multiplier

def factory_partition_size(path: Path) -> int:
    if not path.is_file():
        raise ValueError(f"partition CSV not found: {path}")
    sizes = []
    with path.open(newline="", encoding="utf-8") as source:
        for row in csv.reader(source, skipinitialspace=True):
            if not row or row[0].lstrip().startswith("#"):
                continue
            fields = [field.strip() for field in row]
            if len(fields) < 5:
                raise ValueError("malformed partition CSV row")
            if fields[1] == "app" and fields[2] == "factory":
                sizes.append(parse_size(fields[4]))
    if len(sizes) != 1:
        raise ValueError("partition CSV must define exactly one factory app partition")
    return sizes[0]

def derive_limits(sdkconfig_path: Path, partition_csv: Path) -> tuple[int, int]:
    config = read_sdkconfig(sdkconfig_path)
    if config.get("CONFIG_IDF_TARGET") != "esp32":
        raise ValueError("this guard is specifically for classic ESP32")
    try:
        table_offset = parse_size(config["CONFIG_PARTITION_TABLE_OFFSET"])
    except KeyError as error:
        raise ValueError("missing CONFIG_PARTITION_TABLE_OFFSET") from error
    try:
        bootloader_offset = parse_size(config["CONFIG_BOOTLOADER_OFFSET_IN_FLASH"])
    except KeyError as error:
        raise ValueError("missing CONFIG_BOOTLOADER_OFFSET_IN_FLASH") from error
    bootloader_limit = table_offset - bootloader_offset
    if bootloader_limit <= 0:
        raise ValueError("derived bootloader region is not positive")
    return bootloader_limit, factory_partition_size(partition_csv)

def main() -> int:
    project_dir = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, default=project_dir / "build")
    parser.add_argument("--project-dir", type=Path, default=project_dir)
    parser.add_argument("--sdkconfig", type=Path, default=None)
    parser.add_argument("--partition-csv", type=Path, default=None)
    parser.add_argument("--app-image", type=Path, default=None)
    args = parser.parse_args()
    try:
        sdkconfig_path = args.sdkconfig or (args.project_dir / "sdkconfig")
        partition_csv = args.partition_csv or (args.project_dir / "partitions.csv")
        bootloader_limit, app_limit = derive_limits(sdkconfig_path, partition_csv)
    except (OSError, ValueError, KeyError) as error:
        print(f"FAIL: cannot derive image limits: {error}", file=sys.stderr)
        return 1
    bootloader = args.build_dir / "bootloader" / "bootloader.bin"
    app_image = args.app_image or (args.build_dir / "supa_m521_phase_a.bin")
    if not bootloader.is_file() or not app_image.is_file():
        print("FAIL: bootloader/application build artifact is missing", file=sys.stderr)
        return 1
    boot_size = bootloader.stat().st_size
    boot_margin = bootloader_limit - boot_size
    app_size = app_image.stat().st_size
    app_margin = app_limit - app_size
    print(f"ESP32 bootloader: {boot_size:#x} bytes; derived limit: {bootloader_limit:#x}; headroom: {boot_margin:#x}")
    print(f"ESP32 application: {app_size:#x} bytes; factory partition: {app_limit:#x}; headroom: {app_margin:#x}")
    failed = False
    if boot_margin < MINIMUM_MARGIN:
        print(f"FAIL: bootloader headroom is below the {MINIMUM_MARGIN:#x}-byte minimum", file=sys.stderr)
        failed = True
    if app_margin < 0:
        print("FAIL: application image exceeds the factory partition", file=sys.stderr)
        failed = True
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as summary:
            summary.write("### ESP32 firmware size report\n\n")
            summary.write("| Artifact | Size | Limit | Headroom |\n|---|---:|---:|---:|\n")
            summary.write(f"| Bootloader | `{boot_size:#x}` | `{bootloader_limit:#x}` | `{boot_margin:#x}` |\n")
            summary.write(f"| Application | `{app_size:#x}` | `{app_limit:#x}` | `{app_margin:#x}` |\n")
    return 1 if failed else 0

if __name__ == "__main__":
    raise SystemExit(main())
