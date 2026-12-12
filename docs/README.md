# Documentation Index

## Required reading for AI agents

1. [Repository contribution contract](../AGENTS.md)
2. [Authoritative SUPA project context](ai-context.md)
3. [Naming conventions](standards/naming-conventions.md)
4. [Product Requirements Specification](product-requirements.md)
5. [Oyster Mushroom Cultivation Domain](domain/oyster-mushroom-cultivation.md)
6. [Architecture decisions](architecture/decisions.md)
7. [Detailed roadmap and milestone exit criteria](roadmap-and-milestones.md)

## Product and domain

- [Product Requirements Specification](product-requirements.md) — goals, actors, functional/non-functional requirements, journeys, acceptance criteria, open decisions.
- [Oyster Mushroom Cultivation Domain](domain/oyster-mushroom-cultivation.md) — vocabulary, candidate lifecycle, baglog paths, kumbung, harvest, invariants.

## Standards

- [Naming conventions](standards/naming-conventions.md) — identifier, file, schema, API, event, device, infrastructure, and test naming rules.

## Architecture

- [System architecture overview](architecture/overview.md)
- [Tenancy and identity](architecture/tenancy-and-identity.md)
- [Independent module system and lifecycle](architecture/module-system.md)
- [Platform core and cultivation domain boundaries](architecture/domain-boundaries.md)
- [API and native Android architecture](architecture/api-and-mobile.md)
- [Architecture decisions](architecture/decisions.md)
- [ADR-018: Self-hosted Mosquitto](architecture/adr-018-self-hosted-mosquitto.md)
- [ADR-019 (Proposed): Device PKI trust boundary](architecture/adr/0019-device-pki-trust-boundary.md)
- [ADR-021: Hardware-agnostic IoT and automation](architecture/adr/0021-hardware-agnostic-iot-and-automation.md)
- [Device Registry](architecture/device-registry.md)
- [MQTT broker architecture](architecture/mqtt-broker.md)
- [M5.2.0 Mosquitto POC results](architecture/mqtt-poc-results.md)
- [Device certificate provisioning](architecture/device-provisioning.md)
- [MQTT, ESP32, attendance, and realtime contracts](architecture/integration-contracts.md)
- [Security baseline](architecture/security-baseline.md)
- [Testing and definition of done](architecture/testing-and-quality.md)
- [Operations and deployment principles](architecture/operations-and-deployment.md)

## Delivery and developer workflow

- [Milestone roadmap](roadmap-and-milestones.md)
- [M5.2 device connectivity plan](milestones/m5-2-device-connectivity.md)
- [M5.2.1 Phase A status and acceptance gates](milestones/m5-2-1-phase-a-poc.md)
- [M5.2.1 Lab-safe physical reprovisioning and CSR evidence](milestones/m5-2-1-lab-safe-physical-reprovisioning.md)
- [M5.2.1 post-provisioning read-only inspection](milestones/m5-2-1-post-provisioning-read-only-inspection.md)
- [M5.2.1-A2.2 documentation/evidence reconciliation](milestones/m5-2-1-a2.2-documentation-evidence-reconciliation.md)
- [M5.2.1 Lab-safe consistency, source security and software validation audit](milestones/m5-2-1-lab-safe-consistency-audit.md)
- [M5.2.1 Lab-safe session teardown hardening](milestones/m5-2-1-lab-safe-teardown-hardening.md)
- [M5.2.1-A1 Lab-safe bounded session termination](milestones/m5-2-1-lab-safe-session-termination-a1.md)
- [M5.2.1-A2 Secure Enrollment Vertical Slice](milestones/m5-2-1-a2-secure-enrollment.md)
- [M5.2.1 Phase A A3/A4 software-only status and physical exit gates](milestones/m5-2-1-phase-a-poc.md#a3a4-software-slice-evidence-and-exit-gates)
- [M5.2.1-A4/A5 readiness and execution status (2026-12-11)](milestones/m5-2-1-a4-a5-readiness-2026-12-11.md)
- [A2.1 Device Enrollment and Revocation Recovery Runbook](security/device-enrollment-recovery-runbook.md)
- [M5.2.1 pre-flash safety review](milestones/m5-2-1-preflash-safety-review.md)
- [M5.2.1 physical hardware validation status](milestones/m5-2-1-hardware-validation.md)
- [M5.2.1 post-provisioning read-only inspection](milestones/m5-2-1-post-provisioning-read-only-inspection.md)
- [Short roadmap](roadmap.md)
- [Local development setup](development.md)

## Document authority

- `AGENTS.md` defines how agents and contributors must work in this repository.
- `ai-context.md` is the compact authoritative summary of confirmed project intent and open questions.
- Product/domain documents define user outcomes and validated business requirements; provisional workflows remain explicitly provisional.
- Architecture documents define technical boundaries and constraints.
- `decisions.md` records accepted decisions and open decision points.
- The naming standard governs identifier style and canonical vocabulary; it does not override framework requirements, approved architecture, or external contracts.
- Roadmap documents define sequence and exit criteria, not permission to invent unspecified product requirements.

If documents conflict, do not silently choose. Identify the conflict and request owner clarification or propose an ADR update.
