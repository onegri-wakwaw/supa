# MQTT Broker Architecture

**Status:** Accepted deployment direction; CN-to-username mapping and ACL-file plugin behavior validated in M5.2.0. Registry synchronization, PKI, and production revocation operations remain open.
**Scope:** SUPA device connectivity using self-hosted Eclipse Mosquitto.

## Decision summary

SUPA uses a self-hosted Eclipse Mosquitto 2.x broker for MQTT connectivity. The broker is an infrastructure component, not the source of truth for device identity, tenant ownership, assignment, or lifecycle.

- Django Platform Core and the M5.1 Device Registry remain the control plane and authoritative identity source.
- Mosquitto is the MQTT data-plane endpoint for authenticated device connections and topic-level authorization.
- PKI signing authority is isolated from Django, PostgreSQL, and the broker. The issuer/verifier deployment and operating form remain open in Proposed ADR-019. CA private keys are never stored in Django, PostgreSQL, the repository, or the broker container.
- Backend workers consume inbound MQTT messages and publish authorized outbound messages. They establish explicit service/tenant context when accessing tenant-owned data.
- Broker-specific mechanisms are isolated behind an adapter/integration boundary so MQTT contracts do not depend on Mosquitto-specific APIs.

## Logical architecture

1. **Device:** holds its unique private key and certificate; connects using MQTT over TLS with mutual client authentication.
2. **PKI:** handles enrollment, certificate issuance, renewal, rotation, and revocation.
3. **Mosquitto:** validates the configured trust chain and enforces authentication and authorization policy.
4. **Broker integration:** maps authenticated transport identity to the immutable SUPA device identity and synchronizes authorization state derived from the Device Registry.
5. **Ingestion worker:** validates topic/principal binding, message contract, freshness, and deduplication before domain processing.
6. **Command publisher:** authorizes a command against current tenant/device state, applies expiry and policy, then publishes through a restricted broker identity.
7. **Device Registry:** remains authoritative for device lifecycle, credential metadata, and active tenant assignment.

This is a logical separation. It does not require each component to be a separate microservice or container.

## Network and listener policy

- Use a dedicated TLS listener for device clients; do not expose an anonymous plaintext listener outside isolated local development.
- Require client certificates for device connections (mTLS).
- Use TLS 1.2 or newer, with TLS 1.3 preferred where supported by the deployed Mosquitto/OpenSSL build and target devices.
- Restrict broker management/control interfaces to trusted internal networks.
- Do not expose broker persistence files, password files, private keys, or plugin control sockets to untrusted workloads.
- Separate local development, CI, staging, and production trust roots, certificates, credentials, and broker state.
- Production ingress, firewall rules, resource limits, persistence, backup, and recovery are deployment decisions that require environment-specific runbooks.

## Authentication and identity mapping

A successful TLS handshake proves possession of a private key corresponding to a certificate trusted by the configured CA. It does not by itself prove that the device is currently authorized by SUPA.

The integration must:
- validate certificate chain, validity interval, key usage/extended key usage, and revocation policy;
- resolve a stable certificate identity to one immutable SUPA `device_id`;
- verify that the credential is registered, active, and associated with the device;
- verify that the device lifecycle permits connectivity and that it has one current active tenant assignment;
- reject ambiguous, unknown, expired, revoked, suspended, retired, or unassigned principals;
- ensure the authenticated identity—not a client-supplied username, payload field, or topic segment—is used for authorization.

The Product Owner-approved target profile uses the immutable SUPA Device Registry UUID as CN and `urn:supa:device:{device_id}` as SAN URI; implementation must verify this profile on the exact target hardware and issuer candidates. The M5.2.0 POC validated Mosquitto's `use_identity_as_username true` mapping from CN to broker username, but did not extract/use URI SAN and did not prove Registry authorization. It also validated per-identity ACLs using the ACL-file plugin and SIGHUP reload against an existing subscription. The Device Registry remains the authority for identity and assignment; a broker username alone never proves authorization. See [M5.2.0 POC results](mqtt-poc-results.md).

## Authorization and topic policy

Canonical topic shape:

`platform/{tenant_id}/devices/{device_id}/{message_type}`

A device may access only its own topics under the tenant derived from its current registry assignment. Topic values are checked against the authenticated device principal; payload and topic values are never authoritative identity claims.

Initial direction policy:

| Message type | Device permission | Platform permission |
|---|---|---|
| telemetry | Publish | Subscribe |
| heartbeat | Publish | Subscribe |
| status | Publish | Subscribe |
| command | Subscribe | Publish |
| command_ack | Publish | Subscribe |
| configuration | Subscribe | Publish |

The topic names and direction matrix remain versioned contracts and must be verified against the integration contract before production implementation. Wildcard access is denied by default. A device must not subscribe to another device's topics or publish to another tenant's namespace.

Backend publisher/subscriber identities are separate from device identities and receive only the minimum required topic permissions. Administrative broker credentials are not application credentials.

## Assignment and lifecycle changes

A valid certificate may become unauthorized before its cryptographic expiry. Authorization must therefore reflect current registry state.

- Credential revocation, device suspension/revocation/retirement, assignment release, and reassignment trigger authorization invalidation.
- Reassignment requires old tenant permissions to be removed before the device can be activated for the destination tenant.
- Existing broker sessions affected by a security-critical change must be actively terminated within the approved 60-second propagation target; removing new-handshake authorization alone is insufficient.
- The Product Owner-approved target is effective denial within 60 seconds of a committed lifecycle/credential/assignment change, including existing sessions. The POC verified ACL reload can remove topic permissions from an existing subscription without disconnecting the session; it did not prove session termination, live CRL reload, Registry event propagation, or the 60-second target. Measure and test these in M5.2.1 Phase C/M5.2.3; fail closed on stale or unavailable state.
- If registry or authorization services are unavailable, new or renewed authorization fails closed. Cached policy must have a bounded lifetime and must not silently extend revoked access.

## Messaging reliability

MQTT transport delivery is at least once where QoS and client behavior require it; the application must not claim exactly-once effects.

Inbound messages are validated and persisted through the existing M2 inbox/idempotency foundations before domain side effects. Consumers tolerate duplicate, delayed, and out-of-order delivery. Message freshness is distinct from deduplication.

Outbound commands require authorization, a unique command ID, target device, issue time, expiry, correlation, acknowledgement semantics, and audit. A broker publish acknowledgement does not prove physical execution. Local actuator safety interlocks and failsafes remain effective without cloud connectivity.

Retained messages are disabled by default for commands and other one-shot actions. Any retained state use must be explicitly justified, scoped, and tested for stale data exposure.

## Operations and observability

Record structured connection, authentication, authorization, certificate, and message-processing outcomes. Do not log private keys, full credentials, or unrestricted sensitive payloads.

Monitor at least:
- active connections and connection churn;
- authentication/authorization failures;
- certificate expiry and revocation propagation;
- broker availability and resource use;
- worker lag, retries, and dead-letter counts;
- message freshness and duplicate rates;
- heartbeat/last-seen freshness;
- command expiry and acknowledgement latency.

Broker persistence and backup policy must be based on the chosen session/retained-message behavior. Device telemetry durability belongs to the application ingestion/storage design, not solely to the broker queue.

## Security boundaries

- Device Registry and PostgreSQL remain the source of truth.
- Mosquitto is not a tenant database and must not bypass Django authorization.
- The broker does not accept tenant identity from a device payload as proof.
- CA signing keys are kept outside the application and broker runtime.
- Broker administrators, backend service identities, and device identities are distinct principals.
- No anonymous production access, shared fleet-wide device certificate, or wildcard device ACL is permitted.

## Proof-of-concept exit criteria

Before selecting the final Mosquitto authentication/ACL mechanism, demonstrate:
1. valid device certificate connects; missing, untrusted, expired, and revoked certificates are rejected;
2. certificate identity maps to exactly one registered device;
3. device can publish/subscribe only to its permitted topics;
4. cross-device and cross-tenant publish/subscribe attempts are denied;
5. suspension, credential revocation, assignment release, and reassignment actively terminate affected existing sessions within the approved 60-second target; report measured propagation and test conditions;
6. broker restart and authorization-service outage fail safely;
7. backend service identities have distinct least-privilege permissions;
8. all relevant outcomes are observable without exposing secrets.

## Open decisions

- Final production CA/operator, Root/Intermediate key-custody operations, and HSM/PKCS#11 feasibility; the target hierarchy and POC candidates are in Proposed ADR-019.
- Physical validation and recovery for the approved BLE/Security 2, 15-minute token, unique PoP/QR, and exact hardware/ESP-IDF.
- Validation of the approved CN/SAN certificate profile through hardware, issuer, broker mapping, and full Registry credential binding.
- Dynamic Security plugin versus ACL-file/custom authorization integration.
- Implementation and measured proof of the approved 60-second propagation target for established sessions, including outages and reconciliation.
- Production topology, high availability, backup, and recovery objectives.
- Per-message QoS, retained-message, payload-size, and rate-limit policies.
