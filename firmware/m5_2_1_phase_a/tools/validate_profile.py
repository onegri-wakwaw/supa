#!/usr/bin/env python3
"""Fail-closed validation of generated ESP-IDF profile configuration."""
import argparse
import csv
import hashlib
import re
import sys
from pathlib import Path


def read_config(path: Path) -> dict[str, str]:
    if not path.is_file():
        raise ValueError(f"generated sdkconfig missing: {path}")
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^(CONFIG_[A-Z0-9_]+)=(.*)$", line)
        if match:
            values[match.group(1)] = match.group(2).strip().strip('"')
        elif line.startswith("# CONFIG_") and line.endswith(" is not set"):
            values[line[2:].split(" ", 1)[0]] = "n"
    return values


def partition_rows(path: Path) -> list[list[str]]:
    if not path.is_file():
        raise ValueError(f"partition CSV missing: {path}")
    rows = []
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.reader(stream, skipinitialspace=True):
            if row and not row[0].lstrip().startswith("#"):
                rows.append([field.strip() for field in row])
    return rows


def require(config: dict[str, str], key: str, expected: str) -> None:
    actual = config.get(key, "n")
    if actual != expected:
        raise ValueError(f"{key}: expected {expected}, got {actual}")


def validate(profile: str, sdkconfig: Path, partitions: Path) -> None:
    cfg = read_config(sdkconfig)
    rows = partition_rows(partitions)
    require(cfg, "CONFIG_IDF_TARGET", "esp32")
    require(cfg, "CONFIG_PARTITION_TABLE_CUSTOM", "y")
    if profile == "lab-safe":
        require(cfg, "CONFIG_SUPA_PROFILE_LAB_SAFE", "y")
        for key in (
            "CONFIG_SECURE_FLASH_ENC_ENABLED",
            "CONFIG_SECURE_FLASH_REQUIRE_ALREADY_ENABLED",
            "CONFIG_SECURE_BOOT_V2_ENABLED",
            "CONFIG_NVS_ENCRYPTION",
            "CONFIG_NVS_SEC_KEY_PROTECT_USING_FLASH_ENC",
            "CONFIG_ESP_WIFI_NVS_ENABLED",
            "CONFIG_BT_NIMBLE_NVS_PERSIST",
        ):
            require(cfg, key, "n")
        require(cfg, "CONFIG_LOG_MAXIMUM_LEVEL", "3")
        require(cfg, "CONFIG_LOG_DEFAULT_LEVEL_INFO", "y")
        if any(len(row) > 2 and row[0] == "nvs_keys" for row in rows):
            raise ValueError("lab-safe partition table must not contain nvs_keys")
        if any(len(row) > 5 and "encrypted" in row[5].lower() for row in rows):
            raise ValueError("lab-safe partition table must not mark partitions encrypted")
    elif profile == "production-security":
        require(cfg, "CONFIG_SUPA_PROFILE_LAB_SAFE", "n")
        require(cfg, "CONFIG_SECURE_FLASH_ENC_ENABLED", "y")
        require(cfg, "CONFIG_SECURE_FLASH_REQUIRE_ALREADY_ENABLED", "y")
        require(cfg, "CONFIG_NVS_ENCRYPTION", "y")
        require(cfg, "CONFIG_NVS_SEC_KEY_PROTECT_USING_FLASH_ENC", "y")
        if not any(len(row) > 2 and row[0] == "nvs_keys" for row in rows):
            raise ValueError("production-security partition table must retain nvs_keys")
    elif profile == "ble-provisioning-lab":
        require(cfg, "CONFIG_SUPA_PROFILE_LAB_SAFE", "n")
        for key in (
            "CONFIG_BT_ENABLED",
            "CONFIG_BT_NIMBLE_ENABLED",
            "CONFIG_ESP_PROTOCOMM_SUPPORT_SECURITY_VERSION_2",
            "CONFIG_NETWORK_PROV_BLE_FORCE_ENCRYPTION",
        ):
            require(cfg, key, "y")
        for key in (
            "CONFIG_SECURE_FLASH_ENC_ENABLED",
            "CONFIG_SECURE_FLASH_REQUIRE_ALREADY_ENABLED",
            "CONFIG_SECURE_BOOT_V2_ENABLED",
            "CONFIG_NVS_ENCRYPTION",
            "CONFIG_NVS_SEC_KEY_PROTECT_USING_FLASH_ENC",
        ):
            require(cfg, key, "n")
        require(cfg, "CONFIG_SUPA_SEC2_USERNAME", "wifiprov")
        if any(len(row) > 2 and row[0] == "nvs_keys" for row in rows):
            raise ValueError("ble-provisioning-lab partition table must not contain nvs_keys")
        if any(len(row) > 5 and "encrypted" in row[5].lower() for row in rows):
            raise ValueError("ble-provisioning-lab partition table must not mark partitions encrypted")
    else:
        raise ValueError(f"unsupported profile: {profile}")
    print(f"profile={profile}")
    print(f"sdkconfig={sdkconfig.resolve()}")
    print(f"sdkconfig_sha256={hashlib.sha256(sdkconfig.read_bytes()).hexdigest()}")
    print(f"partition_csv={partitions.resolve()}")
    print(f"partition_sha256={hashlib.sha256(partitions.read_bytes()).hexdigest()}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True, choices=("lab-safe", "production-security", "ble-provisioning-lab"))
    parser.add_argument("--sdkconfig", type=Path, required=True)
    parser.add_argument("--partition-csv", type=Path, required=True)
    args = parser.parse_args()
    try:
        validate(args.profile, args.sdkconfig, args.partition_csv)
    except (OSError, ValueError) as error:
        print(f"PROFILE VALIDATION FAILED: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
