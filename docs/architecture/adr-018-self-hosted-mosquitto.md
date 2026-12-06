# ADR-018: Self-hosted Eclipse Mosquitto for device connectivity

- **Status:** Accepted
- **Date:** 2026-12-06
- **Decision owners:** SUPA Product Owner
- **Scope:** M5.2 MQTT broker deployment and integration boundary

## Context

M5.1 established a platform-owned Device Registry, immutable device identity, historical tenant assignments, device lifecycle, and certificate metadata. It intentionally did not implement a CA, certificate issuance, MQTT authentication, or broker ACLs.

M5.2 needs a secure transport for ESP32 and other registered device clients. The solution must enforce per-device identity and tenant isolation, support credential revocation and reassignment, integrate with existing Django/PostgreSQL controls, and remain operable without prematurely splitting the modular monolith into microservices.

## Decision

SUPA will use a **self-hosted Eclipse Mosquitto 2.x** MQTT broker.

The following constraints are part of this decision:

1. Device connections use MQTT over TLS with mandatory mutual TLS client authentication in non-local environments.
2. Each device has a unique certificate and private key. The private key remains on the device or suitable secure hardware.
3. The M5.1 Device Registry is authoritative for device identity, credential status, lifecycle, and active tenant assignment.
4. Mosquitto is a transport/data-plane component, not the identity or tenant system of record.
5. Authorization is deny-by-default and scoped to each authenticated device's own tenant/device topics.
6. Backend publisher and subscriber identities are separate from device identities and receive least-privilege topic permissions.
7. Certificate revocation, device suspension/revocation/retirement, assignment release, and reassignment must invalidate broker authorization and actively terminate affected existing sessions within the Product Owner-approved 60-second target, measured and tested end to end.
8. PKI and CA signing-key custody remain separate from the Django application, PostgreSQL database, repository, and broker container.
9. MQTT contracts and application code must depend on a broker adapter/contract boundary, not directly on Mosquitto-specific management details.
10. No anonymous or unauthenticated listener may be exposed to production or an untrusted network. The existing anonymous listener is local-development-only.

## Decision consequences

### Positive

- The project controls broker deployment, configuration, and operational policy.
- Mosquitto provides a focused MQTT broker suitable for device connectivity.
- Device identity and tenant authorization remain governed by SUPA's existing registry and application security model.
- A broker adapter boundary preserves the option to change broker implementation later.

### Costs and risks

- SUPA owns broker upgrades, monitoring, persistence, backup/recovery, network exposure, and incident response.
- mTLS lifecycle and authorization synchronization require deliberate integration and tests.
- M5.2.0 validated CN-derived broker usernames, per-identity ACLs, ACL-file plugin reload, and removal of permissions from an existing subscription. It did not prove Registry event synchronization or forced TCP session termination.
- CRL rejection was validated for a new connection after broker restart; live CRL reload and production revocation latency remain open.
- Self-hosting introduces operational responsibilities and availability risks that must be addressed before production scale.

## Alternatives considered

### Managed MQTT broker

Not selected because the owner explicitly chose self-hosted deployment. Managed services may be reconsidered only through a new decision if operational constraints change.

### Other self-hosted brokers

Not selected for this milestone. A future broker replacement remains possible behind the adapter boundary and requires a new ADR with migration and compatibility analysis.

### Anonymous or shared fleet credentials

Rejected. They cannot provide the required per-device attribution, revocation, or tenant isolation.

## M5.2.0 technical proof-of-concept result

M5.2.0 is complete. The pinned Mosquitto 2.1.4-alpine harness passed 12 security assertions in CI run #377. See [M5.2.0 POC findings](mqtt-poc-results.md) for the complete evidence and limitations.

The POC validated:

- mTLS certificate-chain validation and rejection of missing, untrusted, expired, and revoked credentials;
- certificate CN-to-broker-username mapping using a UUID-formatted CN candidate (Registry credential/fingerprint binding remains unimplemented);
- per-device publish/subscribe authorization for the agreed topic matrix;
- denial of cross-device and cross-tenant topic access;
- ACL-file plugin reload and loss of topic permissions for an already-established subscription (actual Registry credential/device/assignment event synchronization remains M5.2.3);
- broker restart and CRL rejection for new connections; live CRL reload and registry/authorization service outage behavior remain M5.2.3 verification;
- message-type-limited backend publisher permissions (commands/configuration allowed; telemetry publishing denied).

Mosquitto CN-to-username mapping and the ACL-file plugin are validated candidates for the current policy matrix. The Product Owner-approved target certificate profile uses the immutable device UUID as CN and also includes a SAN URI; the POC exercised only CN-to-username mapping, not URI SAN extraction. Dynamic Security remains an alternative, not selected or exercised in this POC.

## Remaining integration decisions

- Final production CA product/operator and key-custody implementation; validate the Product Owner-approved bootstrap and certificate profile against hardware and issuer candidates.
- Registry-backed certificate serial/fingerprint verification and current assignment/lifecycle binding.
- Deterministic ACL generation and propagation from Registry events.
- Live CRL reload and implementation evidence for the approved maximum 60-second revocation target, including established-session denial/termination; the POC did not establish these behaviors.
- Production topology, HA, backup, recovery, and capacity targets.

## Out of scope

This ADR selects the MQTT broker only; it does not select the final CA/PKI product or production key-custody implementation, certify the approved enrollment/profile against hardware, or authorize production deployment. The staged enrollment, profile, and revocation direction is recorded in Proposed ADR-019; its hardware validation, CA comparison, and production gates remain open. Production HA topology, telemetry schema, sensor firmware, attendance gateway, and complete actuator command policy remain outside this ADR.

## Related documents

- [MQTT Broker Architecture](mqtt-broker.md)
- [Device Certificate Provisioning](device-provisioning.md)
- [M5.2 Device Connectivity milestone](../milestones/m5-2-device-connectivity.md)
- [M5.1 Device Registry](device-registry.md)
