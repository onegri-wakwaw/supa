#!/usr/bin/env bash
set -Eeuo pipefail

IMAGE="${MQTT_POC_IMAGE:-eclipse-mosquitto:2.1.4-alpine}"
PORT="${MQTT_POC_PORT:-18883}"
CONTAINER="supa-mqtt-poc-$RANDOM-$$"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
WORKDIR="$(mktemp -d)"
CA_DIR="$WORKDIR/ca"
BROKER_DIR="$WORKDIR/broker"
REGISTRY_DB="$WORKDIR/registry.sqlite3"
PASS=0

cleanup() {
  docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
  rm -rf "$WORKDIR"
}
trap cleanup EXIT

fail() {
  echo "FAIL: $*" >&2
  docker logs "$CONTAINER" >&2 2>/dev/null || true
  exit 1
}

pass() {
  PASS=$((PASS + 1))
  echo "PASS: $*"
}

require_command() {
  command -v "$1" >/dev/null 2>&1 || fail "Missing required command: $1"
}

for command in docker openssl mosquitto_pub mosquitto_sub; do
  require_command "$command"
done

umask 077
mkdir -p "$CA_DIR/newcerts" "$BROKER_DIR"
chmod 755 "$BROKER_DIR"
: > "$CA_DIR/index.txt"
printf '1000\n' > "$CA_DIR/serial"
printf '1000\n' > "$CA_DIR/crlnumber"
export CA_DIR

cat > "$WORKDIR/openssl-ca.cnf" <<'EOF'
[ ca ]
default_ca = ca_default

[ ca_default ]
dir = $ENV::CA_DIR
database = $dir/index.txt
new_certs_dir = $dir/newcerts
certificate = $dir/ca.crt
private_key = $dir/ca.key
serial = $dir/serial
crlnumber = $dir/crlnumber
default_md = sha256
default_days = 30
default_crl_days = 30
policy = policy_any
unique_subject = no
copy_extensions = copy

[ policy_any ]
commonName = supplied

[ server_cert ]
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature,keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = DNS:localhost,IP:127.0.0.1

[ client_cert ]
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature
extendedKeyUsage = clientAuth
EOF

openssl req -x509 -newkey rsa:2048 -sha256 -nodes -days 30 \
  -keyout "$CA_DIR/ca.key" -out "$CA_DIR/ca.crt" \
  -subj "/CN=SUPA M5.2 POC Root CA" \
  -addext "basicConstraints=critical,CA:TRUE" \
  -addext "keyUsage=critical,keyCertSign,cRLSign" >/dev/null 2>&1

issue_certificate() {
  local name="$1"
  local common_name="$2"
  local profile="$3"
  openssl req -new -newkey rsa:2048 -nodes \
    -keyout "$WORKDIR/$name.key" -out "$WORKDIR/$name.csr" \
    -subj "/CN=$common_name" >/dev/null 2>&1
  openssl ca -batch -notext -config "$WORKDIR/openssl-ca.cnf" \
    -extensions "$profile" -in "$WORKDIR/$name.csr" \
    -out "$WORKDIR/$name.crt" >/dev/null 2>&1
  chmod 600 "$WORKDIR/$name.key"
  chmod 644 "$WORKDIR/$name.crt"
}

issue_supa_device_certificate() {
  local name="$1"
  local device_id="$2"
  openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes \
    -keyout "$WORKDIR/$name.key" -out "$WORKDIR/$name.csr" \
    -subj "/CN=$device_id" \
    -addext "subjectAltName=URI:urn:supa:device:$device_id" \
    -addext "keyUsage=critical,digitalSignature" \
    -addext "extendedKeyUsage=clientAuth" >/dev/null 2>&1
  openssl ca -batch -notext -config "$WORKDIR/openssl-ca.cnf" \
    -extensions client_cert -in "$WORKDIR/$name.csr" \
    -out "$WORKDIR/$name.crt" >/dev/null 2>&1
  chmod 600 "$WORKDIR/$name.key"
  chmod 644 "$WORKDIR/$name.crt"
  python "$REPO_ROOT/firmware/m5_2_1_phase_a/tools/validate_lab_certificate.py" \
    --csr "$WORKDIR/$name.csr" \
    --certificate "$WORKDIR/$name.crt" \
    --intermediate "$CA_DIR/ca.crt" \
    --root "$CA_DIR/ca.crt" \
    --device-id "$device_id" \
    --max-validity-hours 2160 >/dev/null
}

DEVICE_A="11111111-1111-4111-8111-111111111111"
DEVICE_B="22222222-2222-4222-8222-222222222222"
PUBLISHER="99999999-9999-4999-8999-999999999999"
TENANT_A="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
TENANT_B="bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"

issue_certificate server localhost server_cert
issue_supa_device_certificate device-a "$DEVICE_A"
issue_supa_device_certificate device-b "$DEVICE_B"
issue_certificate platform-publisher "$PUBLISHER" client_cert

openssl req -new -newkey rsa:2048 -nodes \
  -keyout "$WORKDIR/expired-device.key" -out "$WORKDIR/expired-device.csr" \
  -subj "/CN=$DEVICE_A" >/dev/null 2>&1
openssl ca -batch -notext -startdate 20250101000000Z -enddate 20250102000000Z \
  -config "$WORKDIR/openssl-ca.cnf" -extensions client_cert \
  -in "$WORKDIR/expired-device.csr" -out "$WORKDIR/expired-device.crt" >/dev/null 2>&1
chmod 600 "$WORKDIR/expired-device.key"
chmod 644 "$WORKDIR/expired-device.crt"

openssl req -x509 -newkey rsa:2048 -sha256 -nodes -days 30 \
  -keyout "$WORKDIR/rogue-ca.key" -out "$WORKDIR/rogue-ca.crt" \
  -subj "/CN=SUPA M5.2 POC Untrusted CA" \
  -addext "basicConstraints=critical,CA:TRUE" \
  -addext "keyUsage=critical,keyCertSign,cRLSign" >/dev/null 2>&1
openssl req -new -newkey rsa:2048 -nodes \
  -keyout "$WORKDIR/rogue-device.key" -out "$WORKDIR/rogue-device.csr" \
  -subj "/CN=$DEVICE_A" >/dev/null 2>&1
openssl x509 -req -in "$WORKDIR/rogue-device.csr" \
  -CA "$WORKDIR/rogue-ca.crt" -CAkey "$WORKDIR/rogue-ca.key" \
  -CAcreateserial -out "$WORKDIR/rogue-device.crt" -days 30 -sha256 \
  -extfile <(printf '[default]\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=clientAuth\n') \
  >/dev/null 2>&1
chmod 600 "$WORKDIR/rogue-device.key"
chmod 644 "$WORKDIR/rogue-device.crt"

openssl ca -batch -config "$WORKDIR/openssl-ca.cnf" -gencrl \
  -out "$WORKDIR/ca.crl" >/dev/null 2>&1
cp "$CA_DIR/ca.crt" "$BROKER_DIR/ca.crt"
cp "$WORKDIR/server.crt" "$BROKER_DIR/server.crt"
cp "$WORKDIR/server.key" "$BROKER_DIR/server.key"
cp "$WORKDIR/ca.crl" "$BROKER_DIR/ca.crl"
chmod 644 "$BROKER_DIR"/*
docker run --rm --user 0:0 \
  -v "$BROKER_DIR:/mosquitto/poc" \
  --entrypoint /bin/sh "$IMAGE" \
  -c 'chown 1883:1883 /mosquitto/poc/server.key && chmod 0600 /mosquitto/poc/server.key'

python "$REPO_ROOT/infrastructure/mqtt/poc/render_registry_acl.py" \
  --database "$REGISTRY_DB" \
  --tenant-a "$TENANT_A" --tenant-b "$TENANT_B" \
  --device-a "$DEVICE_A" --device-b "$DEVICE_B" \
  --certificate-a "$WORKDIR/device-a.crt" \
  --certificate-b "$WORKDIR/device-b.crt" \
  --output "$WORKDIR/aclfile.initial.devices"
write_full_acl() {
  local device_acl="$1" full_acl="$2"
  cp "$device_acl" "$full_acl"
  cat >> "$full_acl" <<EOF
user $PUBLISHER
topic write platform/+/devices/+/command
topic write platform/+/devices/+/configuration
topic read platform/+/devices/+/telemetry
topic read platform/+/devices/+/heartbeat
topic read platform/+/devices/+/status
topic read platform/+/devices/+/command_ack
EOF
}
write_full_acl "$WORKDIR/aclfile.initial.devices" "$WORKDIR/aclfile.initial"

cat > "$BROKER_DIR/mosquitto.conf" <<'EOF'
persistence false
log_dest stdout
allow_anonymous false
global_plugin /usr/lib/mosquitto_acl_file.so
plugin_opt_acl_file /mosquitto/poc/aclfile

listener 18883
protocol mqtt
cafile /mosquitto/poc/ca.crt
certfile /mosquitto/poc/server.crt
keyfile /mosquitto/poc/server.key
require_certificate true
use_identity_as_username true
tls_version tlsv1.2
crlfile /mosquitto/poc/ca.crl
EOF

start_broker() {
  docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
  docker run -d --name "$CONTAINER" \
    -p "127.0.0.1:$PORT:18883" \
    -v "$BROKER_DIR:/mosquitto/poc:ro" \
    "$IMAGE" /usr/sbin/mosquitto -c /mosquitto/poc/mosquitto.conf >/dev/null
  for _ in $(seq 1 30); do
    if docker logs "$CONTAINER" 2>&1 | grep -q "running"; then
      return 0
    fi
    if ! docker inspect -f '{{.State.Running}}' "$CONTAINER" 2>/dev/null | grep -q true; then
      fail "Mosquitto container exited during startup"
    fi
    sleep 1
  done
  fail "Mosquitto did not become ready"
}

mqtt_pub() {
  local cert="$1" topic="$2" payload="$3"
  shift 3
  mosquitto_pub -h 127.0.0.1 -p "$PORT" -V 5 -q 1 \
    --cafile "$CA_DIR/ca.crt" --cert "$WORKDIR/$cert.crt" \
    --key "$WORKDIR/$cert.key" "$@" -t "$topic" -m "$payload"
}

mqtt_sub() {
  local cert="$1" topic="$2"
  shift 2
  mosquitto_sub -h 127.0.0.1 -p "$PORT" -V 5 \
    --cafile "$CA_DIR/ca.crt" --cert "$WORKDIR/$cert.crt" \
    --key "$WORKDIR/$cert.key" "$@" -t "$topic"
}

install_acl_file() {
  local source_file="$1"
  docker run --rm --user 0:0 \
    -v "$source_file:/tmp/aclfile:ro" \
    -v "$BROKER_DIR:/mosquitto/poc" \
    --entrypoint /bin/sh "$IMAGE" \
    -c 'cp /tmp/aclfile /mosquitto/poc/aclfile && chown 1883:1883 /mosquitto/poc/aclfile && chmod 0600 /mosquitto/poc/aclfile'
}

expect_rejected() {
  local label="$1"
  shift
  if "$@" >/dev/null 2>&1; then
    fail "$label (unexpectedly accepted)"
  fi
  pass "$label"
}

install_acl_file "$WORKDIR/aclfile.initial"
start_broker

# A valid certificate and its CA chain are required.
expect_rejected "connection without a client certificate is rejected" \
  mosquitto_pub -h 127.0.0.1 -p "$PORT" -V 5 --cafile "$CA_DIR/ca.crt" \
  -t "poc/no-certificate" -m "must-not-connect"

expect_rejected "certificate issued by an untrusted CA is rejected" \
  mosquitto_pub -h 127.0.0.1 -p "$PORT" -V 5 --cafile "$CA_DIR/ca.crt" \
  --cert "$WORKDIR/rogue-device.crt" --key "$WORKDIR/rogue-device.key" \
  -t "poc/untrusted" -m "must-not-connect"

expect_rejected "expired client certificate is rejected" \
  mosquitto_pub -h 127.0.0.1 -p "$PORT" -V 5 --cafile "$CA_DIR/ca.crt" \
  --cert "$WORKDIR/expired-device.crt" --key "$WORKDIR/expired-device.key" \
  -t "poc/expired" -m "must-not-connect"

# Verify successful delivery, not just the publisher exit code. The CONNECT
# username is deliberately forged; the certificate CN must remain authoritative.
OUT="$WORKDIR/sub-a-own.out"
mqtt_sub platform-publisher "platform/$TENANT_A/devices/$DEVICE_A/telemetry" -C 1 -W 5 >"$OUT" 2>&1 &
SUB_PID=$!
sleep 1
mqtt_pub device-a "platform/$TENANT_A/devices/$DEVICE_A/telemetry" "device-a-own" \
  -u "$DEVICE_B" -P "ignored-by-mtls"
wait "$SUB_PID" || fail "platform subscriber did not receive device A's own telemetry"
grep -q "device-a-own" "$OUT" || fail "device A's own telemetry was not delivered"
pass "Registry-rendered certificate identity, CN-derived username, and own-topic publish are accepted"

OUT="$WORKDIR/sub-b-own.out"
mqtt_sub platform-publisher "platform/$TENANT_B/devices/$DEVICE_B/telemetry" -C 1 -W 5 >"$OUT" 2>&1 &
SUB_PID=$!
sleep 1
mqtt_pub device-b "platform/$TENANT_B/devices/$DEVICE_B/telemetry" "device-b-own"
wait "$SUB_PID" || fail "platform subscriber did not receive device B's own telemetry"
grep -q "device-b-own" "$OUT" || fail "device B's own telemetry was not delivered"
pass "device B can publish to its own tenant/device topic"

# The platform service may read telemetry but must not publish telemetry.
OUT="$WORKDIR/sub-service-write-denied.out"
mqtt_sub platform-publisher "platform/$TENANT_A/devices/$DEVICE_A/telemetry" -C 1 -W 3 >"$OUT" 2>&1 &
SUB_PID=$!
sleep 1
mqtt_pub platform-publisher "platform/$TENANT_A/devices/$DEVICE_A/telemetry" "service-must-not-publish" || true
if wait "$SUB_PID"; then
  fail "platform publisher wrote to a telemetry topic outside its allowed message types"
fi
pass "backend publisher cannot publish telemetry outside its command/configuration permissions"

# QoS 1 PUBACK success alone is not proof of authorization. Assert that a
# platform subscriber never receives a cross-tenant publish from device A.
OUT="$WORKDIR/sub-cross-publish.out"
mqtt_sub platform-publisher "platform/$TENANT_B/devices/$DEVICE_B/telemetry" -C 1 -W 3 >"$OUT" 2>&1 &
SUB_PID=$!
sleep 1
mqtt_pub device-a "platform/$TENANT_B/devices/$DEVICE_B/telemetry" "must-not-publish" || true
if wait "$SUB_PID"; then
  fail "cross-device/cross-tenant publish reached the subscriber"
fi
pass "cross-device/cross-tenant publish is not delivered"

# A platform service principal may publish a command; only the addressed device may subscribe.
OUT="$WORKDIR/sub-own.out"
mqtt_sub device-a "platform/$TENANT_A/devices/$DEVICE_A/command" -C 1 -W 5 >"$OUT" 2>&1 &
SUB_PID=$!
sleep 1
mqtt_pub platform-publisher "platform/$TENANT_A/devices/$DEVICE_A/command" "command-for-a"
wait "$SUB_PID" || fail "device A could not receive its own command"
grep -q "command-for-a" "$OUT" || fail "device A received no expected command"
pass "device A can subscribe to its own command topic"

OUT="$WORKDIR/sub-b-own-command.out"
mqtt_sub device-b "platform/$TENANT_B/devices/$DEVICE_B/command" -C 1 -W 5 >"$OUT" 2>&1 &
SUB_PID=$!
sleep 1
mqtt_pub platform-publisher "platform/$TENANT_B/devices/$DEVICE_B/command" "command-for-b-own"
wait "$SUB_PID" || fail "device B could not receive its own command"
grep -q "command-for-b-own" "$OUT" || fail "device B received no expected command"
pass "device B can subscribe to its own command topic"

OUT="$WORKDIR/sub-cross.out"
mqtt_sub device-a "platform/$TENANT_B/devices/$DEVICE_B/command" -C 1 -W 3 >"$OUT" 2>&1 &
SUB_PID=$!
sleep 1
mqtt_pub platform-publisher "platform/$TENANT_B/devices/$DEVICE_B/command" "command-for-b"
if wait "$SUB_PID"; then
  fail "cross-device subscription unexpectedly received a command"
fi
pass "cross-device subscription is denied"

# Revoke device B at the CA and verify that a fresh TLS handshake is rejected.
openssl ca -batch -config "$WORKDIR/openssl-ca.cnf" \
  -revoke "$WORKDIR/device-b.crt" -crl_reason keyCompromise >/dev/null 2>&1
openssl ca -batch -config "$WORKDIR/openssl-ca.cnf" -gencrl \
  -out "$WORKDIR/ca.crl" >/dev/null 2>&1
cp "$WORKDIR/ca.crl" "$BROKER_DIR/ca.crl"
docker stop "$CONTAINER" >/dev/null
start_broker
expect_rejected "revoked certificate is rejected on a new connection" \
  mosquitto_pub -h 127.0.0.1 -p "$PORT" -V 5 -q 1 \
  --cafile "$CA_DIR/ca.crt" --cert "$WORKDIR/device-b.crt" \
  --key "$WORKDIR/device-b.key" -t "platform/$TENANT_B/devices/$DEVICE_B/telemetry" \
  -m "must-not-connect"

# Revoke device A's Registry credential while its subscription is already active.
# Re-rendering through the production ACL function and SIGHUP must remove it.
OUT="$WORKDIR/sub-revoked.out"
mqtt_sub device-a "platform/$TENANT_A/devices/$DEVICE_A/command" -C 1 -W 4 >"$OUT" 2>&1 &
SUB_PID=$!
sleep 1
python "$REPO_ROOT/infrastructure/mqtt/poc/render_registry_acl.py" \
  --database "$REGISTRY_DB" \
  --tenant-a "$TENANT_A" --tenant-b "$TENANT_B" \
  --device-a "$DEVICE_A" --device-b "$DEVICE_B" \
  --revoke-device "$DEVICE_A" \
  --output "$WORKDIR/aclfile.revoked.devices"
write_full_acl "$WORKDIR/aclfile.revoked.devices" "$WORKDIR/aclfile.revoked"
install_acl_file "$WORKDIR/aclfile.revoked"
docker kill --signal HUP "$CONTAINER" >/dev/null
sleep 1
mqtt_pub platform-publisher "platform/$TENANT_A/devices/$DEVICE_A/command" "must-not-reach-revoked-device"
if wait "$SUB_PID"; then
  fail "active subscription retained access after ACL revocation"
fi
pass "ACL reload revokes an already-established subscription without broker restart"

echo "M5.2.0 MQTT POC passed: $PASS checks (image: $IMAGE)"
