# M5.2.0 Mosquitto mTLS and ACL proof of concept

This disposable proof of concept validates the broker behavior needed before production integration. It does not provision real devices, connect to the SUPA Device Registry, or use production CA material.

## Requirements

- Linux host or GitHub Actions Ubuntu runner
- Docker Engine
- OpenSSL
- Mosquitto command-line clients (`mosquitto_pub` and `mosquitto_sub`)

Run:

```bash
bash infrastructure/mqtt/poc/run.sh
```

The harness pins the test image to `eclipse-mosquitto:2.1.4-alpine`. Override with `MQTT_POC_IMAGE` only when deliberately testing another version. `MQTT_POC_PORT` defaults to `18883`.

## What it verifies

1. A client without a certificate cannot connect.
2. A client certificate from an untrusted CA cannot connect.
3. An expired client certificate cannot connect.
4. With `require_certificate true` and `use_identity_as_username true`, Mosquitto derives the MQTT username from the client certificate CN; a CONNECT username supplied by the client does not override it.
5. The disposable Registry renderer seeds a fresh SQLite database with two synthetic tenants, assigned devices, and validated active certificate credentials, then grants each device only its exact tenant/device topic paths.
6. Cross-device/cross-tenant publish and subscription attempts do not deliver messages; the backend publisher can send command/configuration messages but cannot publish telemetry.
7. A CA-revoked certificate is rejected on a new TLS connection after the broker loads the updated CRL.
8. Revoking a device credential in the disposable Registry, re-rendering through the production ACL function, and sending SIGHUP causes an already-established subscription to lose access without restarting the broker.

All certificates, keys, CRLs, ACLs, and broker state are generated in a temporary directory and removed on exit. The private keys are disposable test fixtures only. Both device certificate fixtures are P-256, carry the exact `urn:supa:device:{device_uuid}` URI SAN, match their CSRs, and are validated against the temporary test CA for clientAuth-only EKU, digitalSignature-only KeyUsage, and a maximum 90-day validity window before broker startup. They remain host-generated test credentials; this does not prove firmware CSR use or ESP32 TLS interoperability.

## Deliberate limitations

- The POC uses Mosquitto's ACL-file plugin (`/usr/lib/mosquitto_acl_file.so`) and verifies SIGHUP reload plus existing-subscription revalidation on the pinned image. The plugin is the preferred 2.1+ replacement for the legacy `acl_file` directive.
- The test's platform publisher is a privileged service principal with message-type-limited ACLs. Production authorization still belongs to SUPA's backend and must scope each publish to a currently authorized tenant/device.
- CRL rejection is tested for a new TLS handshake; active-session authorization is tested by revoking the fixture credential in the disposable Registry and reloading the Registry-rendered ACL. Production CA/CRL management, an atomic/monitored Registry-to-Mosquitto publisher, and broker ACL synchronization are not implemented.
- The POC proves CN mapping, not URI SAN extraction. Use the immutable device UUID as the canonical certificate CN for this candidate mapping; the registry must verify the complete certificate metadata and active assignment before granting the ACL.
- The harness consumes ACLs rendered from its disposable Registry fixture through the same deterministic function used by the backend tests. Its Registry, certificates, broker, and ACLs are synthetic and ephemeral; this is not a production Registry-to-Mosquitto publisher or end-to-end production synchronization path.
- This does not prove high availability, production load capacity, ESP32 TLS interoperability, or certificate private-key protection on a specific hardware variant.

## Security warning

Never reuse these keys or this CA in any non-POC environment. Do not expose the POC listener to a public network. This harness is not a production deployment configuration.
