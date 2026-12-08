# M5.2.0 M5.2.1-A3 Mosquitto mTLS and ACL proof of concept

This disposable proof of concept validates the broker behavior needed before production integration. It does not provision real devices, connect to the SUPA Device Registry, or use production CA material.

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

All certificates, keys, CRLs, ACLs, bindings, and broker state are generated in a temporary directory and removed on exit. The private keys are disposable test fixtures only. Both device certificate fixtures are P-256, carry the exact `urn:supa:device:{device_uuid}` URI SAN, match their CSRs, and are validated against the temporary test CA for clientAuth-only EKU, digitalSignature-only KeyUsage, and a maximum 90-day validity window before broker startup. They remain host-generated test credentials; this does not prove firmware CSR use or ESP32 TLS interoperability.

## Deliberate limitations

- The plugin in `plugin/` is isolated proof-of-concept code, not a production authentication plugin. It demonstrates that Mosquitto 2.1 exposes the client certificate to an auth plugin and that the Registry fingerprint map can be enforced before ACL evaluation.
- The POC uses Mosquitto's ACL-file plugin (`/usr/lib/mosquitto_acl_file.so`) and verifies SIGHUP reload plus existing-subscription revalidation on the pinned image. The plugin is the preferred 2.1+ replacement for the legacy `acl_file` directive.
- The test's platform publisher is a privileged service principal with message-type-limited ACLs. Its fixture certificate fingerprint is added to the same binding map in the harness; production service identity and authorization still belong to SUPA's backend.
- CRL rejection is tested for a new TLS handshake; active-session authorization is tested by revoking the fixture credential in the disposable Registry and reloading the Registry-rendered ACL and bindings. Production CA/CRL management, a reviewed broker auth plugin, an atomic/monitored Registry-to-Mosquitto publisher, and broker authorization synchronization are not implemented.
- The binding map proves certificate serial/fingerprint authorization at the broker for this POC. It still consumes Registry state through the deterministic renderer used by backend tests; it is not a production Registry-to-Mosquitto publisher or end-to-end production synchronization path.
- This does not prove high availability, production load capacity, ESP32 TLS interoperability, or certificate private-key protection on a specific hardware variant.

## Security warning

Never reuse these keys or this CA in any non-POC environment. Do not expose the POC listener to a public network. This harness is not a production deployment configuration.


## Persistent physical A3 broker

The existing `run.sh` remains the disposable synthetic host-only regression harness.
It starts on loopback, runs its checks, and removes temporary state. It is not the
physical ESP32 broker.

Use `physical.sh` as a separate persistent lab mode. It accepts the actual public
leaf and intermediate chain returned by step-ca, validates the chain against the
pinned step-ca root, validates the leaf identity/profile, and compares the exact SHA-256 fingerprint
with the matching PENDING credential in the configured Device Registry. The A3
proof deliberately uses a narrow pre-activation ACL because the enrollment
workflow binds a new credential as PENDING until a trusted verification step
activates it. This ACL grants only the tested device's own topic permissions; it
does not activate the credential, create fixture rows, or mutate Registry data.

The broker uses two independent trust directions:
- Mosquitto trusts the step-ca root for ESP32 client certificates.
- ESP32 trusts the generated broker server CA for the broker's TLS server certificate.

### Prerequisites

- Linux host with Docker, OpenSSL, Python 3, `ip`, and Django/backend dependencies.
- A private LAN IPv4 address assigned to the laptop.
- A DNS name resolvable by the ESP32 to that LAN IP. mDNS is not assumed.
- An active tenant/device assignment and matching, currently valid PENDING
  credential in the Registry for the issued device leaf certificate.
- The public device leaf PEM, intermediate chain PEM, and pinned step-ca root PEM.
  Never supply or copy a device private key.
- Django database environment variables pointing to the intended SUPA database.
  Use the intended restricted runtime role and tenant RLS; do not substitute a
  database superuser for a tenant-scoped execution.

### Start

Set non-secret identifiers, addresses, and public certificate paths:

```bash
export MQTT_POC_BIND_ADDRESS=192.168.1.20
export MQTT_POC_SERVER_NAME=mqtt-poc.local
export MQTT_POC_DEVICE_ID=11111111-1111-4111-8111-111111111111
export MQTT_POC_TENANT_ID=aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa
export MQTT_POC_DEVICE_CERT=/secure/lab/device-leaf.pem
export MQTT_POC_DEVICE_CHAIN=/secure/lab/device-chain.pem
export MQTT_POC_STEP_CA_ROOT=/secure/lab/step-root.pem

bash infrastructure/mqtt/poc/physical.sh start
```

The IDs/IP are placeholders, not actual Registry values. The DNS name must resolve
from the ESP32; the script does not configure router DNS.

The persistent state defaults to
`$XDG_STATE_HOME/supa/mqtt-a3-physical` or
`$HOME/.local/state/supa/mqtt-a3-physical`, outside the Git working tree. It
contains the disposable broker CA private key, broker server private key,
certificates, generated ACL/binding map, and endpoint metadata. The broker
container is named `supa-mqtt-a3-physical`, restarts unless explicitly stopped,
and publishes only `BIND_ADDRESS:PORT`, never `0.0.0.0`.

The script does not change firewall or DNS rules. The operator must independently
allow the selected TCP port only from the isolated lab network and ensure the
configured DNS name resolves to the selected LAN IP.

### Helper values

Use the endpoint printed by the script:
- `--broker-host`: selected host LAN IPv4 address.
- `--broker-port`: selected port (default 18883).
- `--broker-server-name`: DNS name in the broker certificate SAN.
- `--broker-ca`: `broker/server-ca.crt` from the persistent state directory.

Never disable TLS hostname verification or use a hostname absent from the SAN.

### Stop and preserve evidence

```bash
bash infrastructure/mqtt/poc/physical.sh status
bash infrastructure/mqtt/poc/physical.sh stop
```

`stop` removes only the named broker container and retains its state directory.
Do not delete that directory while an issuance outcome is UNKNOWN or before
evidence review. The script never resets, power-cycles, flashes, erases, or writes
to the ESP32.
