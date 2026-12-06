# M5.2.0 — Mosquitto POC Findings

**Status:** Harness and CI job committed; execution result pending CI.  
**Scope:** Isolated technical validation only. No production broker or device credentials are used.

## Test design

The reproducible harness is [`infrastructure/mqtt/poc/run.sh`](../../infrastructure/mqtt/poc/run.sh). It creates a disposable CA, server certificate, two device certificates, one backend publisher certificate, an untrusted certificate, an expired certificate, and a revocation list. It launches a pinned Mosquitto 2.1.4-alpine container bound only to loopback and removes the temporary workspace on exit.

The CI job installs Mosquitto client utilities and executes the same harness on every relevant pull request.

## Behavior under test

| Area | Assertion |
|---|---|
| mTLS required | Connection without a client certificate is rejected |
| Trust chain | Certificate from an untrusted CA is rejected |
| Certificate validity | Expired client certificate is rejected |
| Certificate identity | Certificate CN becomes the broker username |
| Identity spoofing | MQTT CONNECT username cannot override certificate-derived CN |
| Device publish ACL | Platform subscriber receives telemetry published to the device's own tenant/device topic |
| Tenant/device isolation | Unauthorized cross-tenant publish is not delivered to an authorized subscriber |
| Device subscribe ACL | Device may subscribe to its own command topic |
| Cross-device subscription | Device cannot receive another device's command |
| Backend service least privilege | Platform publisher can send commands but cannot publish telemetry |
| Certificate revocation | CA-revoked certificate is rejected on a fresh TLS connection after broker restart |
| Active subscription authorization | ACL removal plus SIGHUP revokes an already-established subscription without requiring a broker restart |

## Preliminary architecture conclusion

The POC candidate is:

- mTLS on the Mosquitto device listener;
- `require_certificate true`;
- `use_identity_as_username true`, mapping certificate CN to the broker username;
- canonical CN candidate: immutable SUPA device UUID;
- Mosquitto ACL-file plugin with generated per-identity ACL entries;
- ACL reload after registry assignment/lifecycle changes;
- CRL enforcement for new TLS handshakes.

This POC focuses on the ACL-file plugin because a registry-generated per-device topic policy is sufficient for the current topic matrix. The Dynamic Security plugin is not exercised here; it remains an alternative if future requirements justify a role/client management plane. Any adoption would still need a tested mapping to certificate identity and authoritative synchronization with the Device Registry.

## Important security boundary

The harness proves broker-level certificate CN mapping and topic ACL behavior. It does **not** implement or prove the production synchronization adapter between Mosquitto and the Device Registry.

Before M5.2.3 production authorization:
- only the trusted provisioning/CA process may issue certificates for registered device UUIDs;
- certificate serial/fingerprint must be checked against the active `DeviceCredential` record;
- device lifecycle and active `DeviceAssignment` must be checked before generating ACL entries;
- release, reassignment, suspension, and revocation must atomically update the registry/audit state and trigger ACL/CRL publication;
- ACL generation must be deterministic, atomic, validated before reload, and fail closed on invalid output;
- the platform publisher must remain a separate service principal with narrowly scoped message-type permissions;
- the ACL reload/CRL propagation latency must be measured and assigned an operational bound.

An ACL reload can revoke topic permissions while a TCP/MQTT session remains connected. The security requirement is that the existing session can no longer use the revoked subscription or publish permission; forced TCP disconnect is not required by this POC if that property is verified. Certificate revocation for a new handshake is tested separately.

## Not covered

- Django Registry-to-broker synchronization or authorization cache failure behavior;
- active session invalidation by device assignment release/reassignment through real platform events;
- certificate issuance policy and CA key custody;
- OCSP, automated CRL distribution, or maximum production revocation latency;
- hardware-backed private keys and ESP32 TLS interoperability;
- production load, availability, backup/restore, or broker failover;
- MQTT ingestion worker, freshness, deduplication, telemetry schema, or commands.

These remain M5.2.1 onward or explicit M5.2.3 integration acceptance criteria.

## CI result

The result is intentionally not pre-filled. Update this section only after the GitHub Actions job has actually run:

- Workflow: `CI`
- Job: `Mosquitto mTLS and ACL proof of concept`
- Result: pending
