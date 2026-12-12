#!/usr/bin/env bash
# Initialize and start the isolated, disposable step-ca A3 proof of concept.
set -Eeuo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STATE="$HERE/state"
IMAGE="${STEP_CA_IMAGE:-smallstep/step-ca:0.30.2}"
PORT="${STEP_CA_POC_PORT:-19443}"
CA_URL="${STEP_CA_POC_CA_URL:-https://localhost:9000}"

RESET=0
for argument in "$@"; do
  case "$argument" in
    --reset) RESET=1 ;;
    -h|--help)
      echo "Usage: $0 [--reset]"
      echo "Initializes ./state, starts step-ca, and waits for the health check."
      exit 0
      ;;
    *)
      echo "Unknown argument: $argument" >&2
      exit 2
      ;;
  esac
done

for command in docker openssl python3; do
  command -v "$command" >/dev/null 2>&1 || {
    echo "Missing required command: $command" >&2
    exit 1
  }
done
docker compose version >/dev/null 2>&1 || {
  echo "Docker Compose v2 is required" >&2
  exit 1
}

if [[ -e "$STATE" ]]; then
  if [[ "$RESET" -ne 1 ]]; then
    echo "State already exists at $STATE; pass --reset to recreate the disposable CA." >&2
    exit 1
  fi
  docker compose -f "$HERE/compose.yaml" down --remove-orphans >/dev/null 2>&1 || true
  docker rm -f supa-step-ca-poc >/dev/null 2>&1 || true
  rm -rf "$STATE"
fi

umask 077
mkdir -p "$STATE/secrets" "$STATE/templates"
openssl rand -hex 24 > "$STATE/secrets/ca-password"
openssl rand -hex 24 > "$STATE/secrets/provisioner-password"
chmod 600 "$STATE/secrets/ca-password" "$STATE/secrets/provisioner-password"
cp "$HERE/leaf.tpl" "$STATE/templates/supa-device-leaf.tpl"

docker run --rm --user "$(id -u):$(id -g)" \
  -v "$STATE:/home/step" \
  --entrypoint /usr/local/bin/step "$IMAGE" \
  ca init \
    --deployment-type standalone \
    --name "SUPA M5.2.1 A3 Isolated POC" \
    --dns localhost \
    --address 0.0.0.0:9000 \
    --provisioner admin \
    --password-file /home/step/secrets/ca-password \
    --provisioner-password-file /home/step/secrets/provisioner-password \
    --with-ca-url "$CA_URL" >/dev/null

python3 - "$STATE/config/ca.json" <<'PY'
import json
import pathlib
import sys

path = pathlib.Path(sys.argv[1])
config = json.loads(path.read_text(encoding="utf-8"))
provisioners = config.get("authority", {}).get("provisioners", [])
if len(provisioners) != 1:
    raise SystemExit("Expected exactly one provisioner in the disposable CA config")
options = provisioners[0].setdefault("options", {})
x509_options = options.setdefault("x509", {})
x509_options["templateFile"] = "/home/step/templates/supa-device-leaf.tpl"
path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
PY

export STEP_CA_POC_UID="$(id -u)"
export STEP_CA_POC_GID="$(id -g)"
export STEP_CA_POC_PORT="$PORT"
export STEP_CA_IMAGE="$IMAGE"
docker compose -f "$HERE/compose.yaml" up -d --wait --wait-timeout 60

echo "Isolated step-ca is healthy on https://localhost:$PORT"
echo "State: $STATE"
echo "Next: python3 $HERE/exercise_adapter.py --ca-url https://localhost:$PORT/1.0"
