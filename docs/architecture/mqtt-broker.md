# MQTT Broker Architecture

**Status:** Accepted deployment direction; CN-to-username mapping, ACL-file plugin behavior, and bounded active-session revocation validated in the isolated M5.2.1-A3 POC. Production Registry synchronization, PKI, CRL/OCSP, and multi-tenant operation remain open.

**Scope:** SUPA device connectivity using self-hosted Eclipse Mosquitto.

## Decision summary

SUPA uses a self-hosted Eclipse Mosquitto 2.x broker for MQTT connectivity. The broker is an infrastructure component, not the source of truth for device identity, tenant ownership, assignment, or lifecycle.

- Django Platform Core and the M5.1 Device Registry remain the control plane and authoritative identity source.
- Mosquitto is the MQTT data-plane endpoint for authenticated device connections and topic-level authorization.
- A separately operated PKI issues and revokes device certificates. CA private keys are never stored in Django, PostgreSQL, the repository, or the broker container.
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

The M5.2.0 POC validated Mosquitto's TLS client-certificate identity mapping (`use_identity_as_username true`) from certificate Common Name (CN) to broker username. The candidate canonical CN is the immutable SUPA device UUID. This is CN mapping, not URI SAN extraction. The POC validated per-identity topic ACLs using the Mosquitto ACL-file plugin and SIGHUP reload against an already-established subscription. The Device Registry must remain the authority that approves certificate identity and generates broker ACLs; a broker username alone does not prove current tenant assignment. See [M5.2.0 POC results](mqtt-poc-results.md).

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
- Existing broker sessions must be disconnected or otherwise prevented from using stale authorization after a security-critical change.
- The POC verified ACL-file reload can remove topic permissions from an existing subscription without disconnecting the session. The A3 POC adds a one-second broker plugin revalidation that reads the connected client certificate, matches its SHA-256 fingerprint against the current ACTIVE binding map, and force-disconnects clients whose binding disappeared or whose certificate expired. A periodic synchronizer atomically re-renders and reloads the map. With the default five-second sync interval the measured bound is under ten seconds, well within the 60-second objective.
- If registry or authorization services are unavailable, new or renewed authorization fails closed. The plugin's cached authorization has a bounded lifetime (60 seconds in the A3 POC); when it expires without a successful reload, the plugin disconnects every client and denies new connections until authorization is refreshed. A malformed or missing binding map also fails closed.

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
5. suspension, credential revocation, assignment release, and reassignment invalidate existing access within an explicitly agreed bound;
6. broker restart and authorization-service outage fail safely;
7. backend service identities have distinct least-privilege permissions;
8. all relevant outcomes are observable without exposing secrets.

## Open decisions

- PKI implementation and root/intermediate CA operating model.
- Bootstrap/enrollment trust anchor and physical/tenant custody process.
- Final certificate identity field and broker mapping mechanism.
- Dynamic Security plugin versus custom authorization integration.
- Authorization cache strategy and production maximum revocation propagation time (A3 POC: ~7s with 5s sync + 1s tick; 60s fail-closed cache TTL).
- Production topology, high availability, backup, and recovery objectives.
- Per-message QoS, retained-message, payload-size, and rate-limit policies.
