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
5. Per-user ACLs permit publish/subscribe only to the exact tenant/device topic paths.
6. Cross-device/cross-tenant publish and subscription attempts do not deliver messages.
7. The backend publisher can send command/configuration messages but cannot publish telemetry.
8. A CA-revoked certificate is rejected on a new TLS connection after the broker loads the updated CRL.
9. Removing a device's ACL and sending SIGHUP causes an already-established subscription to lose access without restarting the broker.

All certificates, keys, CRLs, ACLs, and broker state are generated in a temporary directory and removed on exit. The private keys are disposable test fixtures only.

## Deliberate limitations

- The POC uses Mosquitto's ACL-file plugin (`/usr/lib/mosquitto_acl_file.so`) and verifies SIGHUP reload plus existing-subscription revalidation on the pinned image. The plugin is the preferred 2.1+ replacement for the legacy `acl_file` directive.
- The test's platform publisher is a privileged service principal with message-type-limited ACLs. Production authorization still belongs to SUPA's backend and must scope each publish to a currently authorized tenant/device.
- CRL rejection is tested for a new TLS handshake. Active-session authorization is tested separately through ACL removal and reload. The CA/CRL process and broker ACL synchronization are not yet connected to Django.
- The POC proves CN mapping, not URI SAN extraction. Use the immutable device UUID as the canonical certificate CN for this candidate mapping; the registry must verify the complete certificate metadata and active assignment before granting the ACL.
- This does not prove high availability, production load capacity, ESP32 TLS interoperability, or certificate private-key protection on a specific hardware variant.

## Security warning

Never reuse these keys or this CA in any non-POC environment. Do not expose the POC listener to a public network. This harness is not a production deployment configuration.
