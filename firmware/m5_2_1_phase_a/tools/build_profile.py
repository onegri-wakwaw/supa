#!/usr/bin/env python3
"""Build a named ESP-IDF profile without flashing or touching eFuses."""
import argparse
import os
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
PROFILES = {
    "lab-safe": {
        "defaults": PROJECT / "profiles/lab-safe/sdkconfig.defaults",
        "partitions": PROJECT / "profiles/lab-safe/partitions.csv",
        "marker": "CONFIG_SUPA_PROFILE_LAB_SAFE=y",
    },
    "production-security": {
        "defaults": PROJECT / "sdkconfig.defaults",
        "partitions": PROJECT / "partitions.csv",
        "marker": "# CONFIG_SUPA_PROFILE_LAB_SAFE is not set",
    },
    "ble-provisioning-lab": {
        "defaults": PROJECT / "profiles/ble-provisioning-lab/sdkconfig.defaults",
        "partitions": PROJECT / "profiles/ble-provisioning-lab/partitions.csv",
        "marker": "# CONFIG_SUPA_PROFILE_LAB_SAFE is not set",
    },
}
FORBIDDEN = {"flash", "erase-flash", "app-flash", "bootloader-flash",
             "partition-table-flash", "efuse-burn", "efuse-burn-key"}


def run(command: list[str], *, env: dict[str, str]) -> None:
    print("+", " ".join(command), flush=True)
    subprocess.run(command, cwd=PROJECT, env=env, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True, choices=sorted(PROFILES))
    parser.add_argument("idf_args", nargs=argparse.REMAINDER,
                        help="idf.py build arguments; hardware write commands are rejected")
    args = parser.parse_args()
    idf_args = args.idf_args or ["build"]
    if idf_args and idf_args[0] == "--":
        idf_args = idf_args[1:]
    if not idf_args:
        idf_args = ["build"]
    if any(token in FORBIDDEN for token in idf_args):
        parser.error("hardware write/erase/eFuse commands are forbidden")

    idf_path = os.environ.get("IDF_PATH")
    if not idf_path or not (Path(idf_path) / "export.sh").is_file():
        parser.error("IDF_PATH must point to the pinned ESP-IDF installation")
    idf_py = Path(idf_path) / "tools/idf.py"
    if not idf_py.is_file():
        parser.error(f"idf.py not found: {idf_py}")
    env = os.environ.copy()
    env.pop("SDKCONFIG_DEFAULTS", None)
    run([sys.executable, str(idf_py), "--version"], env=env)

    spec = PROFILES[args.profile]
    for key in ("defaults", "partitions"):
        if not spec[key].is_file():
            parser.error(f"profile {key} missing: {spec[key]}")
    build_dir = PROJECT / "build" / args.profile
    sdkconfig = build_dir / "sdkconfig"
    build_dir.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable, str(idf_py), "-B", str(build_dir),
        "-D", f"SDKCONFIG={sdkconfig}",
        "-D", f"SDKCONFIG_DEFAULTS={spec['defaults']}",
        *idf_args,
    ]
    run(command, env=env)
    if not sdkconfig.is_file():
        raise RuntimeError(f"ESP-IDF did not generate sdkconfig: {sdkconfig}")
    if spec["marker"] not in sdkconfig.read_text(encoding="utf-8"):
        raise RuntimeError(f"profile marker missing: {args.profile}")
    run([
        sys.executable, str(PROJECT / "tools/validate_profile.py"),
        "--profile", args.profile, "--sdkconfig", str(sdkconfig),
        "--partition-csv", str(spec["partitions"]),
    ], env=env)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, subprocess.CalledProcessError, RuntimeError) as error:
        print(f"PROFILE BUILD FAILED: {error}", file=sys.stderr)
        raise SystemExit(1)
