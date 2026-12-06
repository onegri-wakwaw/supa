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
7. Certificate revocation, device suspension/revocation/retirement, assignment release, and reassignment must invalidate broker authorization and existing sessions within a defined and tested bound.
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
- Dynamic authorization and immediate session invalidation are not assumed to work until demonstrated by a technical POC.
- Self-hosting introduces operational responsibilities and availability risks that must be addressed before production scale.

## Alternatives considered

### Managed MQTT broker

Not selected because the owner explicitly chose self-hosted deployment. Managed services may be reconsidered only through a new decision if operational constraints change.

### Other self-hosted brokers

Not selected for this milestone. A future broker replacement remains possible behind the adapter boundary and requires a new ADR with migration and compatibility analysis.

### Anonymous or shared fleet credentials

Rejected. They cannot provide the required per-device attribution, revocation, or tenant isolation.

## Required technical proof of concept

M5.2.0 must prove the selected Mosquitto integration before production implementation:

- mTLS certificate-chain validation and rejection of missing, untrusted, expired, and revoked credentials;
- unambiguous mapping from certificate identity to one immutable SUPA `device_id`;
- per-device publish/subscribe authorization for the agreed topic matrix;
- denial of cross-device and cross-tenant topic access;
- runtime ACL updates and loss of topic permissions for an already-established subscription (the POC simulates ACL removal; wiring actual credential/device/assignment events to this update is a later integration test);
- broker restart and CRL rejection for new connections; registry/authorization service outage behavior is verified with the Device Registry integration in M5.2.3;
- least-privilege backend service identities;
- observability without logging private keys or secrets.

Mosquitto's CN-to-username behavior and the Dynamic Security plugin are candidates, not pre-approved implementation choices. The POC must test whether the chosen certificate identity field can be extracted and bound safely. A URI SAN must not be assumed to become the broker username without evidence.

## Out of scope

This ADR does not select the CA/PKI product, bootstrap trust model, certificate lifetime, production HA topology, telemetry schema, sensor firmware, attendance gateway, or complete actuator command policy. Those remain explicit M5.2 design/implementation decisions.

## Related documents

- [MQTT Broker Architecture](mqtt-broker.md)
- [Device Certificate Provisioning](device-provisioning.md)
- [M5.2 Device Connectivity milestone](../milestones/m5-2-device-connectivity.md)
- [M5.1 Device Registry](device-registry.md)
