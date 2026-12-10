# M5.2.0 — Mosquitto POC Findings

**Status:** Completed — CI run #377 passed.  
**Scope:** Isolated technical validation only. No production broker, CA, or device credentials are used.

## Test design

The reproducible harness is [`infrastructure/mqtt/poc/run.sh`](../../infrastructure/mqtt/poc/run.sh). It creates disposable CA, server, device, and service certificates, plus untrusted/expired certificates and a CRL. It launches a pinned `eclipse-mosquitto:2.1.4-alpine` container bound only to loopback. Temporary private keys are deleted on exit; the broker container receives only its server key, public CA certificate, CRL, ACL file, and configuration.

## Verified results

**12/12 POC assertions passed.** The same run also passed all five repository CI jobs.

| Area | Verified behavior |
|---|---|
| mTLS required | A client without a certificate is rejected |
| Trust chain | A certificate from an untrusted CA is rejected |
| Certificate validity | An expired client certificate is rejected |
| Certificate identity | Certificate CN becomes the broker username |
| Identity spoofing | A forged MQTT CONNECT username cannot override certificate-derived CN |
| Device publish ACL | Platform subscriber receives telemetry published by a device to its own tenant/device topic |
| Cross-tenant publish | Unauthorized cross-tenant publication is not delivered |
| Device subscribe ACL | Device A and Device B can each subscribe to their own command topic |
| Cross-device subscription | Device A cannot receive Device B's command |
| Backend service least privilege | Platform publisher can publish commands but cannot publish telemetry |
| Certificate revocation | CA-revoked certificate is rejected on a fresh TLS connection after broker restart |
| Active subscription authorization | ACL removal plus SIGHUP revokes an existing subscription's ability to receive messages without broker restart |

**CI evidence:** [Run #377 — all five jobs passed](https://github.com/onegri-wakwaw/supa/actions/runs/47616130591).  
**Tested commit:** `5cdcd53671d103c2351ae739706bfefbb0f64fd0`.

## M5.2.0 architecture outcome

The validated implementation candidate for the next integration stage is:

- mTLS on the Mosquitto device listener;
- `require_certificate true`;
- `use_identity_as_username true`, mapping certificate Common Name (CN) to broker username;
- canonical device CN candidate: immutable SUPA device UUID;
- Mosquitto ACL-file plugin with generated per-identity topic ACL entries;
- ACL-file reload on SIGHUP to revoke topic permissions, including existing subscriptions;
- CRL checking for new TLS handshakes.

This is CN mapping, not URI SAN extraction. The POC proves broker behavior and topic policy, not the Registry-to-broker integration.

The ACL-file plugin is the preferred candidate for the current straightforward per-device topic matrix. Dynamic Security was not exercised in this POC and remains an alternative if SUPA later needs its role/client management model. No custom authorization plugin or CA product is selected here.

## Security boundaries and remaining work

M5.2.0 does **not** implement or prove production synchronization between Mosquitto and the M5.1 Device Registry. Before production authorization in M5.2.3:

- trusted provisioning/CA services must issue certificates only for approved registered devices;
- certificate serial/fingerprint must be bound to the active `DeviceCredential`, not accepted solely because its CN matches a UUID;
- current device lifecycle and active `DeviceAssignment` must be checked before generating ACL entries;
- release, reassignment, suspension, and revocation must update registry/audit state and trigger deterministic, atomic ACL/CRL publication;
- invalid ACL output or unavailable authorization state must fail closed;
- production publisher identities must be tenant-scoped or otherwise constrained by the backend's explicit authorization. The broad platform publisher ACL in this POC is a test-only service principal, not a production tenant permission template;
- ACL/CRL propagation latency and recovery behavior must have a measured operational bound.

An ACL reload prevents an existing session from using revoked topic permissions, but does not itself disconnect the TCP/MQTT session. The M5.2.0 POC verified that an already-established subscription stops receiving messages. The A3 POC added and tested a separate session-kick mechanism as described below.

CRL rejection was tested for a new connection after broker restart. Hot-reloading a changed CRL without restart was **not** tested. Do not claim immediate CRL propagation until that behavior or an alternative revocation mechanism is verified.

## M5.2.1 software-only Registry ACL slice

`backend/platform_core/devices/mqtt_acl.py` now exposes a deterministic tenant ACL renderer. It emits per-device, exact-topic grants only when the tenant is active, the device is currently active and assigned to that tenant, and a currently valid, non-revoked active certificate credential exists. Pending, expired, revoked, suspended, released, or cross-tenant identities receive no grant (Mosquitto default deny). The new backend tests cover pending-to-active credential transitions, lifecycle suspension, expiry, inactive tenant, and tenant isolation.

The disposable broker harness now seeds a fresh SQLite Registry with synthetic active tenants, assignments, and credentials; it obtains device ACLs from this renderer and composes them with a separate test-only service ACL. It tests broker delivery/isolation and verifies that Registry credential revocation followed by ACL re-render and SIGHUP removes an existing subscription's access. This is a synthetic end-to-end software POC, not a production Registry-to-Mosquitto publisher, atomic/monitored synchronization path, or hardware enrollment path. Certificate profile validation is run against both disposable device certificates, including P-256 key, exact SUPA URI SAN, clientAuth-only EKU, digitalSignature-only KeyUsage, key/CSR match, and trust-chain checks. Keys/CSRs are synthetic host artifacts, not ESP32 enrollment artifacts.

## M5.2.1-A3 R1/R3 closure slice

The A3 POC closes the two software blockers that prevented a limited physical session:

- **R1 activation:** `activate_issued_device_credential` and its API/management-command entry points require the exact `BOUND` issuance intent, re-verify the stored leaf and chain against the pinned step-ca root, re-validate certificate profile and CSR key binding, and compare fingerprint, serial, issuer, validity, tenant, device, and active assignment. Positive, negative, replay, tenant-isolation, tampered-intent, and failure-recovery tests pass.
- **R3 revocation:** the broker plugin registers `MOSQ_EVT_TICK`, revalidates each connected client certificate fingerprint every second, and force-disconnects clients whose fingerprint is no longer in the ACTIVE binding map or whose certificate is expired. A broker-side synchronizer renders the live ACTIVE ACL/bindings, atomically replaces the files, and sends `SIGHUP`. The plugin also expires a stale authorization cache and fails closed, so a stopped synchronizer or failed render cannot preserve revoked access.

The disposable harness now runs **22 checks**, including active-session termination timing, reconnect denial, malformed-map fail-closed behavior, broker restart with revoked bindings, and stale-cache fail-closed behavior. In the observed run, an established session was disconnected about 1.2 seconds after the revocation reload; the malformed reload failed closed in tens of milliseconds; and stale-cache expiry disconnected an otherwise valid client without a reload. These measurements are synthetic software evidence, not the physical ESP32 timing result.

## Not covered

- Django Registry-to-broker synchronization or authorization-cache outage behavior in production (A3 covers an isolated periodic synchronizer and bounded fail-closed cache);
- actual lifecycle-event synchronization for suspension, release, and reassignment in production;
- CA software, root/intermediate key custody, enrollment bootstrap, or certificate renewal;
- hot CRL reload, OCSP, or a production revocation-latency objective (A3 measures the POC binding/tick path);
- hardware-backed private keys and ESP32 TLS interoperability;
- production Registry-to-broker publishing, atomic synchronization, monitoring, and recovery;
- production load, availability, backup/restore, or broker failover;
- MQTT ingestion worker, freshness, deduplication, telemetry schema, or complete command lifecycle.

These remain M5.2.1 onward or explicit M5.2.3 integration acceptance criteria.
