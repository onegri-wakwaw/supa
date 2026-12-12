# ADR-021: Hardware-Agnostic IoT Device and Automation Architecture

- **Status:** Accepted
- **Date:** 2026-12-09
- **Decision owners:** SUPA Product Owner / Lead Architect
- **Scope:** tenant device onboarding, supported hardware, connectivity, telemetry, actuators, and automation

## Context

SUPA must support real-world IoT deployments across tenants with different budgets, suppliers, existing equipment, and operational needs. Restricting the platform to one microcontroller family or to devices supplied by SUPA would create unnecessary vendor lock-in and prevent tenants from reusing compatible hardware already installed at their sites.

The ESP32 used by M5.2.1-A3 is the first reference device for validating device identity, certificate provisioning, and secure MQTT connectivity. It is not the exclusive hardware target and does not define the complete IoT product boundary.

SUPA also needs to support both monitoring and control. Devices may read sensors, operate actuators, execute local automation, and accept authorized manual overrides. Safety-critical local behavior must remain available when the network or platform is unavailable.

## Decision

### 1. Hardware-agnostic platform

SUPA will be hardware- and vendor-agnostic. The platform standardizes device identity, authorization, connectivity contracts, message envelopes, capability descriptions, lifecycle, audit, and safety expectations—not a particular board, chip, vendor, or firmware toolchain.

The initial supported/integration target families include, without limitation:

- **Arduino ecosystem:** Uno, Mega, Nano, MKR, Portenta, and compatible boards, subject to actual networking, memory, cryptographic, and interface capabilities.
- **Espressif:** ESP32 family and supported variants.
- **Raspberry Pi microcontrollers:** Pico/RP2040/RP2350 and related boards, directly or through a gateway as appropriate.
- **STM32:** Nucleo, Discovery, and other supported STM32-based controllers.
- **Industrial equipment:** PLCs, industrial controllers, sensors, and existing equipment exposing supported interfaces such as Modbus RTU/TCP over RS-485 or Ethernet.

This list is an architectural direction, not a claim that every board has already been implemented, tested, certified, or can connect directly to the broker.

### 2. Two device sourcing and onboarding paths

SUPA supports both:

1. **SUPA-provided devices:** devices prepared or pre-registered through a SUPA-controlled supply/enrollment process and subsequently claimed or assigned to a tenant.
2. **Tenant-provided devices:** devices acquired independently by a tenant and registered through that tenant's SUPA portal, subject to compatibility checks and the platform's enrollment/security policy.

Both paths converge on the same platform Device Registry, device identity, lifecycle, credential, tenant-assignment, audit, and transport-authorization controls.

An ordinary tenant administrator may register and manage devices within the active tenant scope, including descriptive metadata, site/location, logical purpose, and permitted configuration. Tenant administrators cannot choose arbitrary tenant IDs, bypass enrollment verification, mint trusted credentials, alter platform PKI policy, or activate a device by bypassing trusted credential-verification services. Platform-level services retain control of global trust policy, issuer integration, and platform-wide security/revocation operations.

A claim code or QR code may identify a device or initiate a bounded claim flow. It must not expose a permanent private key or act as an unrestricted reusable credential. Claiming must verify device eligibility and prevent a device already assigned elsewhere from being silently claimed.

### 3. Capability-based connectivity, including gateways

Devices connect using the most appropriate supported transport for their actual capabilities:

- MQTT over authenticated TLS/mTLS for capable networked devices.
- HTTPS or another explicitly versioned authenticated adapter where appropriate.
- Local serial, UART, I2C, SPI, GPIO, RS-485/Modbus, or vendor protocols behind a trusted device adapter or gateway.

Not every microcontroller is required to run MQTT, TLS, or the full SUPA device security stack directly. Resource-constrained boards and legacy equipment may connect through a supported gateway. The gateway must have its own registered identity and authorization; it must not erase the identity, provenance, or tenant scope of downstream devices. Where downstream devices cannot authenticate independently, the gateway must preserve a trustworthy mapping between each downstream source and its measurements/commands, and the limitation must be explicit in the device model and security posture.

Protocol adapters must normalize data into versioned SUPA message contracts. Tenant and device identifiers supplied in a payload are not trusted merely because they appear in the payload; they must be checked against the authenticated device/gateway identity and Registry assignment.

### 4. Device responsibilities and platform responsibilities

The device layer is responsible for hardware-facing work: sensor acquisition, actuator I/O, bounded local control loops, local safety interlocks, buffering/retry where feasible, and secure communication appropriate to its capability.

SUPA backend services are responsible for tenant authorization, device lifecycle and credential policy, durable telemetry ingestion, validation, storage, audit, cross-device/business workflows, platform-level automation, and delivery of authorized configuration/commands.

The web portal and native Android client provide tenant-scoped monitoring, configuration, alerts, and authorized manual-control workflows. They do not communicate with actuators by bypassing the backend/device authorization boundary.

### 5. Monitoring, automation, and manual override

SUPA will support both:

- **Local automation:** executes on the controller or local gateway and continues to enforce configured safety behavior when internet access or the SUPA backend is unavailable.
- **Platform automation:** executes in SUPA services for workflows requiring centralized data, cross-device coordination, schedules, or business context. It may issue authenticated commands to eligible devices.

Manual override is a first-class capability, subject to the device's declared capabilities and tenant authorization. Override policies must define scope, priority, expiry/duration, audit trail, and behavior after expiry or loss of connectivity. A manual request must not bypass hard safety interlocks, electrical/mechanical limits, emergency stops, or other locally enforced protections. The exact priority and expiry semantics are to be specified by the relevant actuator/automation contract before production use.

A device must have a documented safe behavior for loss of network, stale commands, invalid configuration, sensor failure, and restart. The platform must not assume that remote control is continuously available.

### 6. Capability and compatibility model

Device capability declarations describe what a device or gateway can actually do (for example, temperature sensing, humidity sensing, relay output, PWM, Modbus master, or local rule execution). A capability declaration is descriptive and does not itself grant authorization.

SUPA will define versioned compatibility profiles/contracts for device identity, telemetry, heartbeat/status, configuration, command, acknowledgement, time/freshness, and error reporting. Hardware support is conditional on meeting the relevant profile's functional, security, and operational requirements. A family name or Arduino compatibility alone does not imply automatic support for every board or shield.

## Consequences

### Positive

- Tenants can use SUPA-provided hardware, independently purchased devices, and compatible equipment already deployed.
- SUPA avoids lock-in to ESP32, Arduino, or any single vendor.
- Constrained and legacy hardware can be integrated through appropriately secured gateways.
- Monitoring and automation can expand incrementally without moving business logic into every firmware image.
- Local control remains resilient to WAN/backend outages, while platform automation can coordinate tenant workflows.

### Trade-offs and obligations

- SUPA must maintain versioned protocol contracts, hardware capability profiles, adapter/gateway implementations, and compatibility tests.
- Gateway identity, downstream-device provenance, and authorization require explicit design and audit.
- Not all devices can offer equivalent security. Direct mTLS, gateway-mediated connectivity, key storage, update mechanisms, and physical tamper resistance must be evaluated per profile.
- Automation and override require safety analysis, bounded command semantics, local interlocks, and clear failure behavior before controlling real equipment.
- Supporting a hardware family is a staged engineering commitment; this ADR does not claim that all listed hardware has working firmware or has passed conformance tests.

## Implementation guidance

1. Keep M5.1 Device Registry and the platform identity/credential boundary as the source of truth for device identity and tenant assignment.
2. Treat the current ESP32 A3 path as the first reference implementation of secure direct device enrollment and MQTT connectivity, not as a universal firmware requirement.
3. Keep tenant-facing registration and device management within tenant authorization and RLS boundaries.
4. Add hardware-specific firmware/adapters behind stable SUPA connectivity and message contracts.
5. Introduce gateway registration and downstream-device mapping as explicit domain concepts before relying on gateways in production.
6. Design telemetry first, then add configuration/command/acknowledgement and automation contracts with idempotency, freshness, authorization, audit, and safety requirements.
7. Do not enable remote actuator control in production until the relevant device profile, local safety behavior, override semantics, and failure-mode tests are accepted.

## Related documents

- [System architecture overview](overview.md)
- [Device Registry](device-registry.md)
- [Device PKI trust boundary (ADR-019)](adr/0019-device-pki-trust-boundary.md)
- [MQTT broker architecture](mqtt-broker.md)
- [Device provisioning](device-provisioning.md)
- [Integration contracts](integration-contracts.md)
- [Security baseline](security-baseline.md)
- [Architecture decisions index](decisions.md)
