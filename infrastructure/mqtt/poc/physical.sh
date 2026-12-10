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
AUTHORIZATION_TTL_SECONDS="${MQTT_POC_AUTHORIZATION_TTL_SECONDS:-50}"
AUTHORIZATION_SYNC_SECONDS="${MQTT_POC_AUTHORIZATION_SYNC_SECONDS:-5}"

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
  [[ "$AUTHORIZATION_TTL_SECONDS" =~ ^[0-9]+$ ]] && (( AUTHORIZATION_TTL_SECONDS >= 1 && AUTHORIZATION_TTL_SECONDS <= 55 )) \
    || fail "authorization TTL must be between 1 and 55 seconds (strictly below the 60-second ceiling)"
  [[ "$AUTHORIZATION_SYNC_SECONDS" =~ ^[0-9]+$ ]] && (( AUTHORIZATION_SYNC_SECONDS >= 1 && AUTHORIZATION_SYNC_SECONDS <= 300 )) \
    || fail "invalid authorization sync interval"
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
    --env "SUPA_MQTT_AUTHORIZATION_TTL_SECONDS=$AUTHORIZATION_TTL_SECONDS" \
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
  echo "Next: run A3 helper with --public-material-dir and --wait-for-broker, activate the issued credential, then physical.sh bind."
  echo "No firewall/DNS changes were made. Restrict TCP/$PORT to the isolated lab network and resolve $SERVER_NAME to $MQTT_POC_BIND_ADDRESS."
}
install_and_reload_authorization() {
  local next_acl="$BROKER_DIR/aclfile.next" next_bindings="$BROKER_DIR/cert_bindings.next"
  [[ ! -e "$next_acl" && ! -e "$next_bindings" ]] || fail "stale .next files exist; inspect broker state manually"
  if ! python3 "$ROOT/infrastructure/mqtt/poc/render_live_registry_acl.py" "$@" \
      --acl-output "$next_acl" --bindings-output "$next_bindings"; then
    rm -f "$next_acl" "$next_bindings"
    fail "live Registry authorization render failed; broker state was not changed"
  fi
  if ! docker run --rm --user 0:0 -v "$BROKER_DIR:/mosquitto/poc" --entrypoint /bin/sh "$IMAGE" \
      -c 'chown 1883:1883 /mosquitto/poc/aclfile.next /mosquitto/poc/cert_bindings.next && chmod 0600 /mosquitto/poc/aclfile.next /mosquitto/poc/cert_bindings.next'; then
    rm -f "$next_acl" "$next_bindings"
    fail "could not prepare rendered authorization files; broker state was not changed"
  fi
  mv "$next_acl" "$BROKER_DIR/aclfile"
  mv "$next_bindings" "$BROKER_DIR/cert_bindings"
  docker kill --signal HUP "$CONTAINER" >/dev/null
  sleep 1
  docker inspect -f '{{.State.Running}}' "$CONTAINER" | grep -q true || fail "broker stopped during authorization reload"
  if docker logs --since 5s "$CONTAINER" 2>&1 | grep -Eiq "registry_cert_binding: (cannot open|cannot stat|malformed|invalid|overlong|duplicate|map exceeds|out of memory)"; then
    fail "Mosquitto reported a certificate-binding map reload error; preserve logs and inspect state"
  fi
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
  install_and_reload_authorization \
    --tenant-id "$MQTT_POC_TENANT_ID" --device-id "$MQTT_POC_DEVICE_ID" \
    --device-certificate "$MQTT_POC_DEVICE_CERT"
  [[ -s "$BROKER_DIR/cert_bindings" ]] || fail "no ACTIVE credential was bound; activate the issued credential first"
  cat > "$STATE_DIR/endpoint.txt" <<EOF
broker_host=$MQTT_POC_BIND_ADDRESS
broker_port=$PORT
broker_server_name=$SERVER_NAME
tenant_id=$MQTT_POC_TENANT_ID
device_id=$MQTT_POC_DEVICE_ID
status=bound-active-credential
EOF
  chmod 0600 "$STATE_DIR/endpoint.txt"
  echo "Live Registry ACTIVE credential fingerprint bound and broker ACL reloaded."
  echo "The broker grants only the target device's own tenant/device topics."
}

sync_device_authorization() {
  common_preflight
  docker inspect -f '{{.State.Running}}' "$CONTAINER" 2>/dev/null | grep -q true || fail "physical broker is not running; run physical.sh prepare first"
  [[ -s "$BROKER_DIR/step-ca-root.crt" ]] || fail "prepared broker trust root is missing"
  install_and_reload_authorization --tenant-id "$MQTT_POC_TENANT_ID"
  if [[ -s "$BROKER_DIR/cert_bindings" ]]; then
    status_value="authorization-synchronized"
  else
    status_value="authorization-empty"
  fi
  cat > "$STATE_DIR/endpoint.txt" <<EOF
broker_host=$MQTT_POC_BIND_ADDRESS
broker_port=$PORT
broker_server_name=$SERVER_NAME
tenant_id=$MQTT_POC_TENANT_ID
status=$status_value
EOF
  chmod 0600 "$STATE_DIR/endpoint.txt"
  echo "Broker authorization reloaded from live Registry; revoked or expired sessions are disconnected within one second."
}
watch_authorization() {
  common_preflight
  echo "Watching live Registry authorization every ${AUTHORIZATION_SYNC_SECONDS}s (broker cache TTL ${AUTHORIZATION_TTL_SECONDS}s)."
  echo "Revocations are applied automatically; stop with Ctrl-C."
  trap 'echo "Authorization watch stopped."; exit 0' INT TERM
  while true; do
    if ! ( sync_device_authorization >/dev/null ); then
      echo "WARNING: authorization sync failed; broker keeps the last atomic state and will fail closed when its cache expires." >&2
    fi
    sleep "$AUTHORIZATION_SYNC_SECONDS"
  done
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
  physical.sh bind      # bind an ACTIVE ESP32 credential and Registry ACL; SIGHUP reload
  physical.sh sync      # re-render live ACTIVE authorization; disconnect revoked/expired sessions
  physical.sh watch     # repeat sync every MQTT_POC_AUTHORIZATION_SYNC_SECONDS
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
restricted, non-superuser, NOBYPASSRLS runtime role for bind/sync/watch. The script
does not open firewall ports, alter DNS, modify Registry rows, or touch the ESP32.
stop removes only the named broker container and retains private lab state.

bind requires the issued credential to be ACTIVE. Activate it first with
`python manage.py activate_device_credential --tenant-id ... --intent-id ...`.
sync renders the whole tenant's current ACTIVE authorization;
after a revocation it removes the fingerprint (denying reconnect) and the broker
plugin disconnects any existing session on that fingerprint within 1 second.

Run `physical.sh watch` while devices are connected. Each cycle re-renders the
live ACTIVE authorization and atomically reloads the broker. With the default
5-second sync interval and 1-second plugin tick, revocation reaches connected
sessions in roughly 7 seconds. If the watcher or Registry is unavailable, the
broker keeps the last atomic state only until MQTT_POC_AUTHORIZATION_TTL_SECONDS
(default 50, hard maximum 55) expires, then disconnects every client and denies new connections.
The plugin measures this TTL with CLOCK_MONOTONIC. The 55-second cap leaves nominal
margin below 60 seconds for the one-second tick; a host that is paused or cannot
schedule the broker cannot provide a hard real-time disconnect guarantee.
EOF
}
case "${1:-}" in
  prepare) prepare ;;
  bind) bind_device ;;
  sync) sync_device_authorization ;;
  watch) watch_authorization ;;
  status) status ;;
  stop) stop ;;
  *) usage; exit 2 ;;
esac
