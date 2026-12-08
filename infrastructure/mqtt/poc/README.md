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
