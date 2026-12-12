# M5.2.0 M5.2.1-A3 Mosquitto mTLS and ACL proof of concept

This disposable proof of concept validates the broker behavior needed before production integration. Its synthetic harness does not use production CA material or real devices; the separate persistent physical A3 mode below reads ACTIVE authorization from the live Registry.

## Requirements

- Linux host or GitHub Actions Ubuntu runner
- Docker Engine (the harness builds a pinned test plugin and pulls the pinned broker image)
- OpenSSL
- Mosquitto command-line clients (`mosquitto_pub` and `mosquitto_sub`)

Run:

```bash
bash infrastructure/mqtt/poc/run.sh
```

The harness pins the test broker image to `eclipse-mosquitto:2.1.4-alpine`. Override with `MQTT_POC_IMAGE` only when deliberately testing another version. `MQTT_POC_PORT` defaults to `18883`. The test-only certificate-binding plugin is built from the exact Mosquitto 2.1.4 headers in `plugin/` and can be overridden with `MQTT_POC_PLUGIN_IMAGE`.

## What it verifies

1. A client without a certificate cannot connect.
2. A client certificate from an untrusted CA cannot connect.
3. An expired client certificate cannot connect.
4. A valid, trusted certificate with the correct device CN and URI SAN but an unregistered serial/fingerprint is rejected by the Registry certificate-binding plugin.
5. The plugin computes the SHA-256 fingerprint of the TLS client certificate, finds the active Registry binding, and replaces the MQTT username with the bound device UUID. A forged CONNECT username cannot override it.
6. The disposable Registry renderer seeds a fresh SQLite database with two synthetic tenants, assigned devices, and validated active certificate credentials, then grants each device only its exact tenant/device topic paths. It also renders the fingerprint-to-device map consumed by the plugin.
7. Cross-device/cross-tenant publish and subscription attempts do not deliver messages; the backend publisher can send command/configuration messages but cannot publish telemetry.
8. A CA-revoked certificate is rejected on a new TLS connection after the broker loads the updated CRL.
9. Revoking a device credential in the disposable Registry, re-rendering both the ACL and certificate-binding map through the production renderer, and sending SIGHUP removes the binding and revokes an already-established subscription without restarting the broker.
10. The broker plugin revalidates connected certificate fingerprints on a one-second tick and force-disconnects a revoked or expired client. The harness measures termination from the revocation reload and asserts it is under 60 seconds.
11. A malformed binding map reload fails closed, disconnects already-authenticated clients, and denies new connections.
12. A broker restart with the revoked-state map preserves deny-by-default, and an expired authorization cache disconnects otherwise valid clients and denies new connections without any reload.

All certificates, keys, CRLs, ACLs, bindings, and broker state are generated in a temporary directory and removed on exit. The private keys are disposable test fixtures only. Both device certificate fixtures are P-256, carry the exact `urn:supa:device:{device_uuid}` URI SAN, match their CSRs, and are validated against the temporary test CA for clientAuth-only EKU, digitalSignature-only KeyUsage, and a maximum 90-day validity window before broker startup. They remain host-generated test credentials; this does not prove firmware CSR use or ESP32 TLS interoperability.

## Deliberate limitations

- The plugin in `plugin/` is isolated proof-of-concept code, not a production authentication plugin. It demonstrates that Mosquitto 2.1 exposes the client certificate to an auth plugin and that the Registry fingerprint map can be enforced before ACL evaluation.
- The POC uses Mosquitto's ACL-file plugin (`/usr/lib/mosquitto_acl_file.so`) and verifies SIGHUP reload plus existing-subscription revalidation on the pinned image. The plugin is the preferred 2.1+ replacement for the legacy `acl_file` directive.
- The test's platform publisher is a privileged service principal with message-type-limited ACLs. Its fixture certificate fingerprint is added to the same binding map in the harness; production service identity and authorization still belong to SUPA's backend.
- CRL rejection is tested for a new TLS handshake. Active-session authorization is tested by revoking the fixture credential in the disposable Registry, reloading the Registry-rendered ACL and bindings, and letting the plugin tick disconnect the stale session. Production CA/CRL management, a reviewed production broker auth plugin, and a production Registry-to-Mosquitto publisher remain unimplemented. The physical harness provides a periodic Registry synchronizer and a bounded fail-closed authorization cache for the isolated A3 POC.
- The regenerated CRL is explicitly made world-readable (`0644`) before the broker reloads it. Without that mode the unprivileged broker user can fail to read the CRL and reject otherwise valid handshakes, so the harness treats CRL readability as part of the reload path.
- The binding map proves certificate serial/fingerprint authorization at the broker for this POC. It still consumes Registry state through the deterministic renderer used by backend tests; it is not a production Registry-to-Mosquitto publisher or end-to-end production synchronization path.
- This does not prove high availability, production load capacity, ESP32 TLS interoperability, or certificate private-key protection on a specific hardware variant.

## Security warning

Never reuse these keys or this CA in any non-POC environment. Do not expose the POC listener to a public network. This harness is not a production deployment configuration.


## Persistent physical A3 broker

The existing `run.sh` remains the disposable synthetic host-only regression harness.
It starts on loopback, runs its checks, and removes temporary state. It is not the
physical ESP32 broker.

The physical A3 broker listens on **port 18883 over TLS/mTLS**
(`require_certificate true`); `physical.sh` publishes it as
`$MQTT_POC_BIND_ADDRESS:${MQTT_POC_PORT:-18883}:18883`. This is distinct from the
repository's Compose **development** broker, which listens on **port 1883 as
plaintext** with `allow_anonymous true` and must never be used for the A3 device
session. The disposable `run.sh` harness also uses 18883, but only on loopback
(`127.0.0.1`), so it is not reachable from the ESP32.

Use `physical.sh` as a separate persistent lab mode. It accepts the actual public
leaf and intermediate chain returned by step-ca, validates the chain against the
pinned step-ca root, validates the leaf identity/profile, and compares the exact SHA-256 fingerprint
with a matching ACTIVE credential in the configured Device Registry. The A3
workflow activates a new credential only after the issuance intent is `BOUND` and
the stored certificate is re-validated. The resulting ACL grants only the tested
device's own topic permissions; it does not create fixture rows or mutate Registry
data.

The broker uses two independent trust directions:
- Mosquitto trusts the step-ca root for ESP32 client certificates.
- ESP32 trusts the generated broker server CA for the broker's TLS server certificate.

### Prerequisites

- Linux host with Docker, OpenSSL, Python 3, `ip`, and Django/backend dependencies.
- A private LAN IPv4 address assigned to the laptop.
- A DNS name resolvable by the ESP32 to that LAN IP. mDNS is not assumed.
- An active tenant/device assignment and a `BOUND` issuance intent whose verified
  public certificate has been activated as a currently valid ACTIVE credential in
  the Registry for the issued device leaf certificate.
- The public device leaf PEM, intermediate chain PEM, and pinned step-ca root PEM.
  Never supply or copy a device private key.
- Django database environment variables pointing to the intended SUPA database.
  Use POSTGRES_APP_USER as a non-owner, non-superuser, NOBYPASSRLS runtime role
  with row_security enabled; do not substitute a database owner or superuser.

### Prepare broker before the ESP32 session

The broker must exist before the helper sends the certificate to the device. The
certificate fingerprint is not known until the isolated step-ca issuance finishes,
so the workflow is intentionally split into prepare and bind.

Set non-secret network/tenant values and the pinned step-ca root:

~~~bash
export MQTT_POC_BIND_ADDRESS=192.168.1.20
export MQTT_POC_SERVER_NAME=mqtt-poc.home.arpa
export MQTT_POC_TENANT_ID=aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa
export MQTT_POC_STEP_CA_ROOT=/secure/lab/step-root.pem
export MQTT_POC_PORT=18883
export MQTT_POC_STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/supa/mqtt-a3-physical"
export MQTT_POC_DEVICE_ID=11111111-1111-4111-8111-111111111111
export MQTT_POC_PEER_DEVICE_ID=22222222-2222-4222-8222-222222222222
export MQTT_POC_OTHER_TENANT_ID=bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb

bash infrastructure/mqtt/poc/physical.sh prepare
~~~

The IDs/IP are placeholders, not actual Registry values. The DNS name must
resolve on the host to the selected LAN IP (the script checks this with getent)
and must also resolve from the ESP32. The script does not configure router DNS. prepare
creates the broker server CA/SAN certificate, installs the pinned Mosquitto
plugin, and starts the persistent broker with an empty deny-all ACL.

The persistent state defaults to
$XDG_STATE_HOME/supa/mqtt-a3-physical or
$HOME/.local/state/supa/mqtt-a3-physical, outside the Git working tree. It
contains the disposable broker CA private key, server private key, certificates,
ACL/binding map, and endpoint metadata. The broker container is named
supa-mqtt-a3-physical, restarts unless explicitly stopped, and publishes only
BIND_ADDRESS:PORT, never 0.0.0.0.

The script does not change firewall or DNS rules. The operator must independently
allow the selected TCP port only from the isolated lab network and ensure the
configured DNS name resolves to the selected LAN IP.

### Run the A3 helper and bind the issued certificate

Run the helper in API issuance mode with --public-material-dir and
--wait-for-broker. The helper writes only the public leaf and public chain
outside the repository, then pauses while the ESP32 retains its private key in
RAM:

~~~bash
python firmware/m5_2_1_phase_a/tools/send_a3_live_session.py \
  --port /dev/serial/by-id/usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0 \
  --device-id "$MQTT_POC_DEVICE_ID" \
  --csr-output /secure/lab/a3-device.csr.pem \
  --root "$MQTT_POC_STEP_CA_ROOT" \
  --broker-ca "$MQTT_POC_STATE_DIR/broker/server-ca.crt" \
  --broker-host "$MQTT_POC_BIND_ADDRESS" \
  --broker-port "$MQTT_POC_PORT" \
  --broker-server-name "$MQTT_POC_SERVER_NAME" \
  --tenant-id "$MQTT_POC_TENANT_ID" \
  --peer-device-id "$MQTT_POC_PEER_DEVICE_ID" \
  --other-tenant-id "$MQTT_POC_OTHER_TENANT_ID" \
  --api-base-url "$A3_HTTPS_API_URL" \
  --api-ca-file "$A3_API_TLS_CA_PEM" \
  --public-material-dir /secure/lab/a3-public-material \
  --wait-for-broker
~~~

Use real UUIDs and local file paths; the values above are examples. Set
POSTGRES_APP_USER and the remaining PostgreSQL connection variables to the
restricted Registry runtime role/database. The renderer rejects superuser or
BYPASSRLS roles. Wi-Fi password and
enrollment token remain hidden TTY prompts, never CLI arguments or environment
variables.

While the helper is paused, use a second terminal with the same broker/Registry
environment and set the two public material paths printed by the helper. First
process the exact intent printed by the helper, then activate the issued
credential, then bind it:

~~~bash
# process-intent.sh prints the durable intent UUID; use that same value here.
bash infrastructure/a3-lab/process-intent.sh <tenant-uuid> <intent-uuid>
export SUPA_STEP_CA_ROOT_CERTIFICATE="$MQTT_POC_STEP_CA_ROOT"
python backend/manage.py activate_device_credential \
  --tenant-id <tenant-uuid> \
  --intent-id <intent-uuid> \
  --device-id "$MQTT_POC_DEVICE_ID"
~~~

Activation re-verifies the stored leaf/chain against the pinned step-ca root,
re-validates the certificate profile and CSR key binding, and requires the
intent, credential, device, tenant, active assignment, fingerprint, serial,
issuer, and validity to match. It is idempotent and audited. The command derives
the bound credential from the intent when `--credential-id` is omitted; never
activate a credential whose intent is not `BOUND`.

~~~bash
export MQTT_POC_DEVICE_CERT=/secure/lab/a3-public-material/device-leaf.pem
export MQTT_POC_DEVICE_CHAIN=/secure/lab/a3-public-material/device-chain.pem
export MQTT_POC_BIND_ADDRESS=192.168.1.20
export MQTT_POC_SERVER_NAME=mqtt-poc.home.arpa
export MQTT_POC_TENANT_ID=aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa
export MQTT_POC_STEP_CA_ROOT=/secure/lab/step-root.pem
export MQTT_POC_STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/supa/mqtt-a3-physical"
export MQTT_POC_DEVICE_ID=11111111-1111-4111-8111-111111111111

# Reuse the configured PostgreSQL runtime DB environment, including POSTGRES_APP_USER.
bash infrastructure/mqtt/poc/physical.sh bind
~~~

bind validates the chain to the same pinned step-ca root, checks the exact ACTIVE
credential and assignment in the live PostgreSQL Registry using the configured
POSTGRES_APP_USER role (NOSUPERUSER, NOBYPASSRLS), writes the device-only
ACL/fingerprint map, and sends SIGHUP so Mosquitto reloads both.

Start the bounded authorization synchronizer in a third terminal before the
device connects:

~~~bash
bash infrastructure/mqtt/poc/physical.sh watch
~~~

With the default five-second sync interval and one-second plugin tick, a
revocation reaches an established session in roughly seven seconds. If the
synchronizer or Registry fails, the broker keeps the last atomic state only until
`MQTT_POC_AUTHORIZATION_TTL_SECONDS` (default 60) expires, then disconnects all
clients and denies new connections.


Return to the helper terminal and press Enter only after bind reports success.
The firmware session deadline is 180 seconds from CSR_READY, so keep the bind
terminal ready and complete this handoff promptly. The helper then sends the
public certificate material to the ESP32, which validates it and performs mTLS
plus positive/negative topic tests. If the session times out, assume the RAM-only
private key is lost: do not reuse that CSR/certificate for a new session; reconcile
the issuance and revoke/recover the exact pending credential before a fresh CSR.

The public material directory and files are created with restrictive permissions
and are never overwritten. Keep them only as sanitized public evidence; never
store a device private key, Wi-Fi password, enrollment token, or CA password there.

### Stop and preserve evidence

```bash
bash infrastructure/mqtt/poc/physical.sh status
bash infrastructure/mqtt/poc/physical.sh stop
```

`stop` captures the broker's Docker logs to broker/mosquitto.log, removes only
the named broker container, and retains its state directory. Do not delete that
directory while an issuance outcome is UNKNOWN or before evidence review. The script never resets, power-cycles, flashes, erases, or writes
to the ESP32.
