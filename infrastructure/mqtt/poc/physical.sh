#!/usr/bin/env bash
# Persistent, lab-only physical A3 Mosquitto broker. No board operations.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
IMAGE="${MQTT_POC_IMAGE:-eclipse-mosquitto:2.1.4-alpine}"
PLUGIN_IMAGE="${MQTT_POC_PLUGIN_IMAGE:-supa-mqtt-poc-plugin:2.1.4}"
CONTAINER="supa-mqtt-a3-physical"
PORT="${MQTT_POC_PORT:-18883}"
SERVER_NAME="${MQTT_POC_SERVER_NAME:-mqtt-poc.home.arpa}"
STATE_DIR="${MQTT_POC_STATE_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/supa/mqtt-a3-physical}"
BROKER_DIR="$STATE_DIR/broker"

fail() { echo "ERROR: $*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || fail "missing command: $1"; }
validate_state_dir() {
  python3 - "$STATE_DIR" "$ROOT" <<'PY'
import pathlib, sys
state = pathlib.Path(sys.argv[1]).expanduser().resolve()
root = pathlib.Path(sys.argv[2]).resolve()
if state == root or root in state.parents or state == pathlib.Path.home().resolve():
    raise SystemExit("state directory must be a dedicated path outside the Git tree and not the home directory")
print(state)
PY
}
common_preflight() {
  for command in docker openssl python3 ip getent; do need "$command"; done
  [[ -n "${MQTT_POC_BIND_ADDRESS:-}" ]] || fail "MQTT_POC_BIND_ADDRESS is required"
  [[ -n "${MQTT_POC_SERVER_NAME:-}" ]] || fail "MQTT_POC_SERVER_NAME is required"
  [[ -n "${MQTT_POC_STEP_CA_ROOT:-}" && -s "$MQTT_POC_STEP_CA_ROOT" ]] || fail "MQTT_POC_STEP_CA_ROOT must name the pinned step-ca root PEM"
  [[ -n "${MQTT_POC_TENANT_ID:-}" ]] || fail "MQTT_POC_TENANT_ID is required"
  [[ "$MQTT_POC_TENANT_ID" =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$ ]] || fail "tenant ID must be canonical UUID"
  [[ "$SERVER_NAME" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ ]] || fail "invalid broker DNS name"
  [[ "$PORT" =~ ^[0-9]{1,5}$ ]] && (( PORT > 0 && PORT < 65536 )) || fail "invalid broker port"
  ip -o -4 addr show | awk '{print $4}' | cut -d/ -f1 | grep -Fxq "$MQTT_POC_BIND_ADDRESS" \
    || fail "MQTT_POC_BIND_ADDRESS is not assigned to a local IPv4 interface"
  getent ahostsv4 "$SERVER_NAME" | awk '{print $1}' | sort -u | grep -Fxq "$MQTT_POC_BIND_ADDRESS" \
    || fail "broker DNS name must resolve on this host to MQTT_POC_BIND_ADDRESS; configure local DNS before prepare"
  python3 - "$MQTT_POC_BIND_ADDRESS" "$SERVER_NAME" <<'PY'
import ipaddress, re, sys
address = ipaddress.ip_address(sys.argv[1])
if not address.is_private or address.is_loopback or address.is_link_local or address.is_unspecified:
    raise SystemExit("broker bind address must be private, non-loopback and non-link-local IPv4")
name = sys.argv[2]
pattern = r"(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(?:\.(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?))*"
if not re.fullmatch(pattern, name):
    raise SystemExit("broker server name must be a DNS hostname, not an IP literal")
PY
  STATE_DIR="$(validate_state_dir)"
  BROKER_DIR="$STATE_DIR/broker"
  [[ ! -L "$BROKER_DIR" ]] || fail "broker state directory must not be a symlink"
}
write_server_material() {
  local ca_key="$BROKER_DIR/server-ca.key" ca_cert="$BROKER_DIR/server-ca.crt"
  local server_key="$BROKER_DIR/server.key" server_csr="$BROKER_DIR/server.csr"
  local server_cert="$BROKER_DIR/server.crt" extensions="$BROKER_DIR/server.ext"
  if [[ -e "$server_cert" || -e "$server_key" || -e "$ca_key" || -e "$ca_cert" ]]; then
    [[ -s "$server_cert" && -s "$server_key" && -s "$ca_key" && -s "$ca_cert" ]] \
      || fail "incomplete broker server PKI state; preserve it and inspect manually"
    openssl x509 -in "$server_cert" -noout -checkhost "$SERVER_NAME" >/dev/null \
      || fail "existing broker certificate SAN does not match $SERVER_NAME"
    openssl verify -CAfile "$ca_cert" "$server_cert" >/dev/null \
      || fail "existing broker server certificate is not signed by its stored lab CA"
    local cert_pub key_pub
    cert_pub="$(openssl x509 -in "$server_cert" -pubkey -noout | openssl pkey -pubin -outform DER | sha256sum | awk '{print $1}')"
    key_pub="$(openssl pkey -in "$server_key" -pubout -outform DER | sha256sum | awk '{print $1}')"
    [[ "$cert_pub" == "$key_pub" ]] || fail "existing broker server certificate and private key do not match"
    return
  fi
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes \
    -sha256 -days 30 -subj "/CN=SUPA A3 Physical Broker Lab CA" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -keyout "$ca_key" -out "$ca_cert" >/dev/null 2>&1
  chmod 0600 "$ca_key"
  openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes \
    -subj "/CN=$SERVER_NAME" -keyout "$server_key" -out "$server_csr" >/dev/null 2>&1
  chmod 0600 "$server_key"
  cat > "$extensions" <<EOF
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature
extendedKeyUsage=serverAuth
subjectAltName=DNS:$SERVER_NAME
EOF
  openssl x509 -req -in "$server_csr" -CA "$ca_cert" -CAkey "$ca_key" \
    -CAcreateserial -out "$server_cert" -days 30 -sha256 -extfile "$extensions" >/dev/null 2>&1
  chmod 0644 "$ca_cert" "$server_cert"
  openssl x509 -in "$server_cert" -noout -checkhost "$SERVER_NAME" >/dev/null \
    || fail "generated broker certificate SAN validation failed"
}
prepare() {
  common_preflight
  [[ -z "$(docker ps -aq -f "name=^/$CONTAINER$")" ]] || fail "container $CONTAINER already exists; stop it before prepare"
  umask 077
  mkdir -p "$BROKER_DIR"
  chmod 0700 "$STATE_DIR"
  chmod 0755 "$BROKER_DIR"
  if [[ -s "$BROKER_DIR/aclfile" || -s "$BROKER_DIR/cert_bindings" ]]; then
    fail "state already contains a bound device; preserve it and choose a new MQTT_POC_STATE_DIR for a new run"
  fi
  openssl x509 -in "$MQTT_POC_STEP_CA_ROOT" -noout -checkend 0 >/dev/null || fail "step-ca root certificate is expired"
  openssl x509 -in "$MQTT_POC_STEP_CA_ROOT" -noout -text | grep -q "CA:TRUE" || fail "step-ca trust anchor is not a CA certificate"
  local supplied_root stored_root
  supplied_root="$(openssl x509 -in "$MQTT_POC_STEP_CA_ROOT" -noout -fingerprint -sha256 | sed 's/^.*=//;s/://g' | tr 'A-F' 'a-f')"
  if [[ -s "$BROKER_DIR/step-ca-root.crt" ]]; then
    stored_root="$(openssl x509 -in "$BROKER_DIR/step-ca-root.crt" -noout -fingerprint -sha256 | sed 's/^.*=//;s/://g' | tr 'A-F' 'a-f')"
    [[ "$supplied_root" == "$stored_root" ]] || fail "stored broker client trust root differs; preserve state and use a new state directory"
  else
    cp "$MQTT_POC_STEP_CA_ROOT" "$BROKER_DIR/step-ca-root.crt"
    chmod 0644 "$BROKER_DIR/step-ca-root.crt"
  fi
  write_server_material
  docker build -q -t "$PLUGIN_IMAGE" "$ROOT/infrastructure/mqtt/poc/plugin" >/dev/null
  docker run --rm --entrypoint cat "$PLUGIN_IMAGE" \
    /usr/local/lib/mosquitto_registry_cert_binding.so > "$BROKER_DIR/registry_cert_binding.so"
  chmod 0755 "$BROKER_DIR/registry_cert_binding.so"
  : > "$BROKER_DIR/aclfile"
  : > "$BROKER_DIR/cert_bindings"
  chmod 0600 "$BROKER_DIR/aclfile" "$BROKER_DIR/cert_bindings"
  cat > "$BROKER_DIR/mosquitto.conf" <<'EOF'
persistence false
log_dest stdout
allow_anonymous false
plugin /mosquitto/poc/registry_cert_binding.so
plugin_opt_map_file /mosquitto/poc/cert_bindings
global_plugin /usr/lib/mosquitto_acl_file.so
plugin_opt_acl_file /mosquitto/poc/aclfile
listener 18883
protocol mqtt
cafile /mosquitto/poc/step-ca-root.crt
certfile /mosquitto/poc/server.crt
keyfile /mosquitto/poc/server.key
require_certificate true
tls_version tlsv1.2
EOF
  chmod 0644 "$BROKER_DIR/mosquitto.conf"
  docker run --rm --user 0:0 -v "$BROKER_DIR:/mosquitto/poc" --entrypoint /bin/sh "$IMAGE" \
    -c 'chown 1883:1883 /mosquitto/poc/server.key /mosquitto/poc/aclfile /mosquitto/poc/cert_bindings && chmod 0600 /mosquitto/poc/server.key /mosquitto/poc/aclfile /mosquitto/poc/cert_bindings'
  docker run -d --name "$CONTAINER" --restart unless-stopped \
    --publish "$MQTT_POC_BIND_ADDRESS:$PORT:18883/tcp" \
    --volume "$BROKER_DIR:/mosquitto/poc:ro" \
    "$IMAGE" /usr/sbin/mosquitto -c /mosquitto/poc/mosquitto.conf >/dev/null
  for _ in $(seq 1 30); do
    if docker logs "$CONTAINER" 2>&1 | grep -q "running"; then break; fi
    if ! docker inspect -f '{{.State.Running}}' "$CONTAINER" 2>/dev/null | grep -q true; then
      docker logs "$CONTAINER" >&2 || true
      fail "Mosquitto container exited during startup"
    fi
    sleep 1
  done
  docker inspect -f '{{.State.Running}}' "$CONTAINER" | grep -q true || fail "Mosquitto did not become ready"
  cat > "$STATE_DIR/endpoint.txt" <<EOF
broker_host=$MQTT_POC_BIND_ADDRESS
broker_port=$PORT
broker_server_name=$SERVER_NAME
tenant_id=$MQTT_POC_TENANT_ID
status=prepared-awaiting-device-binding
EOF
  chmod 0600 "$STATE_DIR/endpoint.txt"
  echo "A3 physical broker is prepared with an empty deny-all ACL."
  cat "$STATE_DIR/endpoint.txt"
  echo "Broker server CA for helper --broker-ca: $BROKER_DIR/server-ca.crt"
  echo "Pinned step-ca client trust root: $BROKER_DIR/step-ca-root.crt"
  echo "Next: run A3 helper with --public-material-dir and --wait-for-broker, then physical.sh bind."
  echo "No firewall/DNS changes were made. Restrict TCP/$PORT to the isolated lab network and resolve $SERVER_NAME to $MQTT_POC_BIND_ADDRESS."
}
bind_device() {
  common_preflight
  [[ -n "${MQTT_POC_DEVICE_ID:-}" ]] || fail "MQTT_POC_DEVICE_ID is required"
  [[ "$MQTT_POC_DEVICE_ID" =~ ^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$ ]] || fail "device ID must be canonical UUID v4"
  [[ -n "${MQTT_POC_DEVICE_CERT:-}" && -s "$MQTT_POC_DEVICE_CERT" ]] || fail "MQTT_POC_DEVICE_CERT must name the issued public leaf PEM"
  [[ -n "${MQTT_POC_DEVICE_CHAIN:-}" && -s "$MQTT_POC_DEVICE_CHAIN" ]] || fail "MQTT_POC_DEVICE_CHAIN must name the issued intermediate/root chain PEM"
  docker inspect -f '{{.State.Running}}' "$CONTAINER" 2>/dev/null | grep -q true || fail "physical broker is not running; run physical.sh prepare first"
  [[ -s "$BROKER_DIR/step-ca-root.crt" ]] || fail "prepared broker trust root is missing"
  [[ -s "$BROKER_DIR/aclfile" && ! -s "$BROKER_DIR/cert_bindings" ]] && fail "inconsistent broker ACL/binding state"
  [[ ! -s "$BROKER_DIR/cert_bindings" ]] || fail "a device is already bound; use a new state directory for another physical run"
  local supplied_root stored_root
  supplied_root="$(openssl x509 -in "$MQTT_POC_STEP_CA_ROOT" -noout -fingerprint -sha256 | sed 's/^.*=//;s/://g' | tr 'A-F' 'a-f')"
  stored_root="$(openssl x509 -in "$BROKER_DIR/step-ca-root.crt" -noout -fingerprint -sha256 | sed 's/^.*=//;s/://g' | tr 'A-F' 'a-f')"
  [[ "$supplied_root" == "$stored_root" ]] || fail "bind step-ca root differs from broker's prepared client trust anchor"
  openssl verify -CAfile "$BROKER_DIR/step-ca-root.crt" -untrusted "$MQTT_POC_DEVICE_CHAIN" \
    "$MQTT_POC_DEVICE_CERT" >/dev/null || fail "device certificate chain does not validate to prepared step-ca root"
  local next_acl="$BROKER_DIR/aclfile.next" next_bindings="$BROKER_DIR/cert_bindings.next"
  [[ ! -e "$next_acl" && ! -e "$next_bindings" ]] || fail "stale .next files exist; inspect broker state manually"
  python3 "$ROOT/infrastructure/mqtt/poc/render_live_registry_acl.py" \
    --tenant-id "$MQTT_POC_TENANT_ID" --device-id "$MQTT_POC_DEVICE_ID" \
    --device-certificate "$MQTT_POC_DEVICE_CERT" \
    --acl-output "$next_acl" --bindings-output "$next_bindings"
  docker run --rm --user 0:0 -v "$BROKER_DIR:/mosquitto/poc" --entrypoint /bin/sh "$IMAGE" \
    -c 'chown 1883:1883 /mosquitto/poc/aclfile.next /mosquitto/poc/cert_bindings.next && chmod 0600 /mosquitto/poc/aclfile.next /mosquitto/poc/cert_bindings.next'
  mv "$next_acl" "$BROKER_DIR/aclfile"
  mv "$next_bindings" "$BROKER_DIR/cert_bindings"
  docker kill --signal HUP "$CONTAINER" >/dev/null
  sleep 1
  docker inspect -f '{{.State.Running}}' "$CONTAINER" | grep -q true || fail "broker stopped during authorization reload"
  if docker logs --since 5s "$CONTAINER" 2>&1 | grep -Eiq "registry_cert_binding: (cannot open|malformed|invalid|map exceeds|out of memory)"; then
    fail "Mosquitto reported a certificate-binding map reload error; preserve logs and inspect state"
  fi
  cat > "$STATE_DIR/endpoint.txt" <<EOF
broker_host=$MQTT_POC_BIND_ADDRESS
broker_port=$PORT
broker_server_name=$SERVER_NAME
tenant_id=$MQTT_POC_TENANT_ID
device_id=$MQTT_POC_DEVICE_ID
status=bound-pending-credential
EOF
  chmod 0600 "$STATE_DIR/endpoint.txt"
  echo "Live Registry PENDING credential fingerprint bound and broker ACL reloaded."
  echo "The broker grants only the target device's own tenant/device topics."
}
status() {
  need docker
  STATE_DIR="$(validate_state_dir)"
  BROKER_DIR="$STATE_DIR/broker"
  docker ps -a --filter "name=^/$CONTAINER$" --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
  [[ -f "$STATE_DIR/endpoint.txt" ]] && cat "$STATE_DIR/endpoint.txt" || true
}
stop() {
  need docker
  STATE_DIR="$(validate_state_dir)"
  BROKER_DIR="$STATE_DIR/broker"
  if [[ -n "$(docker ps -aq -f "name=^/$CONTAINER$")" ]]; then
    mkdir -p "$BROKER_DIR"
    docker logs "$CONTAINER" > "$BROKER_DIR/mosquitto.log" 2>&1 || true
    chmod 0600 "$BROKER_DIR/mosquitto.log"
    docker rm -f "$CONTAINER"
  else
    echo "Container $CONTAINER is already absent."
  fi
  echo "Persistent broker state and captured logs retained at $STATE_DIR; review evidence before manual deletion."
}
usage() {
  cat <<'EOF'
Usage:
  physical.sh prepare   # create server PKI/plugin and start deny-all persistent broker
  physical.sh bind      # bind issued ESP32 certificate fingerprint and Registry ACL; SIGHUP reload
  physical.sh status
  physical.sh stop

Common required environment:
  MQTT_POC_BIND_ADDRESS   private IPv4 address assigned to laptop LAN interface
  MQTT_POC_SERVER_NAME    DNS name resolvable by ESP32; used for TLS SNI
  MQTT_POC_STEP_CA_ROOT  pinned step-ca root PEM
  MQTT_POC_TENANT_ID     active tenant UUID in configured PostgreSQL Registry

Additional bind environment:
  MQTT_POC_DEVICE_ID     immutable Device Registry UUID
  MQTT_POC_DEVICE_CERT   issued public ESP32 leaf PEM from helper output
  MQTT_POC_DEVICE_CHAIN  issued intermediate/root chain PEM from helper output

Set DJANGO_DB_ENGINE=django.db.backends.postgresql and POSTGRES_APP_USER to the
restricted, non-superuser, NOBYPASSRLS runtime role for bind. The script does not
open firewall ports, alter DNS, modify Registry rows, or touch the ESP32.
stop removes only the named broker container and retains private lab state.
EOF
}
case "${1:-}" in
  prepare) prepare ;;
  bind) bind_device ;;
  status) status ;;
  stop) stop ;;
  *) usage; exit 2 ;;
esac
