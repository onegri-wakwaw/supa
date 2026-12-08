#!/usr/bin/env bash
# Start a lab-only HTTPS reverse proxy; does not start or mutate the ESP32.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
HERE="$ROOT/infrastructure/a3-lab"
STATE_DIR="${A3_LAB_STATE_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/supa/a3-lab}"
DATA_DIR="$STATE_DIR/caddy-data"
API_HOSTNAME="${A3_API_HOSTNAME:-supa-api.home.arpa}"
API_BIND_ADDRESS="${A3_API_BIND_ADDRESS:-}"
API_PORT="${A3_API_PORT:-8443}"
fail() { echo "ERROR: $*" >&2; exit 1; }
for command in docker python3 ip getent curl openssl; do
  command -v "$command" >/dev/null 2>&1 || fail "missing command: $command"
done
[[ -n "$API_BIND_ADDRESS" ]] || fail "set A3_API_BIND_ADDRESS to the laptop's private LAN IPv4 address"
[[ "$API_PORT" =~ ^[0-9]{1,5}$ ]] && (( API_PORT > 0 && API_PORT < 65536 )) || fail "invalid A3_API_PORT"
ip -o -4 addr show | awk '{print $4}' | cut -d/ -f1 | grep -Fxq "$API_BIND_ADDRESS" || fail "API bind address is not assigned to a local interface"
python3 - "$API_BIND_ADDRESS" "$API_HOSTNAME" <<'PY'
import ipaddress, re, sys
address = ipaddress.ip_address(sys.argv[1])
if not address.is_private or address.is_loopback or address.is_link_local or address.is_unspecified:
    raise SystemExit("API bind address must be private, non-loopback and non-link-local IPv4")
name = sys.argv[2]
pattern = r"(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(?:\.(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?))*"
if not re.fullmatch(pattern, name):
    raise SystemExit("API hostname must be a DNS hostname, not an IP literal")
PY
getent ahostsv4 "$API_HOSTNAME" | awk '{print $1}' | sort -u | grep -Fxq "$API_BIND_ADDRESS" || fail "$API_HOSTNAME must resolve locally to $API_BIND_ADDRESS; configure local DNS first"
curl --noproxy '*' --fail --silent --show-error http://127.0.0.1:8000/api/schema/ -o /dev/null || fail "Django API is not responding on 127.0.0.1:8000; start start-api.sh first"
mkdir -p "$DATA_DIR"
chmod 0700 "$STATE_DIR" "$DATA_DIR"
export A3_API_HOSTNAME="$API_HOSTNAME" A3_API_BIND_ADDRESS="$API_BIND_ADDRESS" A3_API_PORT="$API_PORT" A3_CADDY_DATA_DIR="$DATA_DIR"
docker compose -f "$HERE/compose.yaml" up -d --wait --wait-timeout 60
ROOT_CERT="$STATE_DIR/api-root.crt"
rm -f "$ROOT_CERT.tmp"
for _ in $(seq 1 30); do
  if docker cp "supa-a3-api-https:/data/caddy/pki/authorities/local/root.crt" "$ROOT_CERT.tmp" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
[[ -s "$ROOT_CERT.tmp" ]] || fail "Caddy internal root CA was not created; inspect container logs and preserve its data directory"
install -m 0644 "$ROOT_CERT.tmp" "$ROOT_CERT"
rm -f "$ROOT_CERT.tmp"
openssl x509 -in "$ROOT_CERT" -noout -checkend 0 >/dev/null || fail "Caddy internal root certificate is invalid or expired"
openssl s_client -connect "$API_BIND_ADDRESS:$API_PORT" -servername "$API_HOSTNAME" -CAfile "$ROOT_CERT" -verify_return_error </dev/null 2>&1 | grep -q "Verify return code: 0" || fail "HTTPS certificate verification failed"
curl --noproxy '*' --fail --silent --show-error --resolve "$API_HOSTNAME:$API_PORT:$API_BIND_ADDRESS" --cacert "$ROOT_CERT" "https://$API_HOSTNAME:$API_PORT/api/schema/" -o /dev/null || fail "HTTPS API schema request failed"
echo "A3 HTTPS API proxy is ready."
echo "API_BASE_URL=https://$API_HOSTNAME:$API_PORT"
echo "API_CA_FILE=$ROOT_CERT"
echo "Listener=$API_BIND_ADDRESS:$API_PORT (private LAN only)"
echo "No firewall or DNS changes were made. Keep the Caddy data directory private."
