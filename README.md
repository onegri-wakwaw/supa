# SUPA

SUPA is an architecture-first modular, multi-tenant platform foundation. The initial architecture combines a Django modular monolith, a native Kotlin Android client, ESP32/MQTT IoT integration, and vendor-neutral attendance device adapters.

## Start here

**For every AI agent and contributor: read [AGENTS.md](AGENTS.md) first, then [docs/ai-context.md](docs/ai-context.md).** These documents explain the project intent, confirmed decisions, constraints, open questions, and expected working practices.

## Project documentation

- [Authoritative AI project context](docs/ai-context.md)
- [Documentation index](docs/README.md)
- [Architecture overview](docs/architecture/overview.md)
- [Architecture decisions (ADRs)](docs/architecture/decisions.md)
- [Tenancy and identity](docs/architecture/tenancy-and-identity.md)
- [Module system](docs/architecture/module-system.md)
- [Domain boundaries](docs/architecture/domain-boundaries.md)
- [API and Android architecture](docs/architecture/api-and-mobile.md)
- [IoT and attendance contracts](docs/architecture/integration-contracts.md)
- [Security baseline](docs/architecture/security-baseline.md)
- [Testing strategy](docs/architecture/testing-and-quality.md)
- [Operations and deployment](docs/architecture/operations-and-deployment.md)
- [Detailed roadmap and milestone gates](docs/roadmap-and-milestones.md)
- [Local development](docs/development.md)

## Current status

This repository is in the foundation stage. Documentation and local development scaffolding are being established before the implementation of platform core and business workflows. Candidate business capabilities are not final until confirmed by the project owner.

## Development branch

The current foundation work is on `feat/architecture-foundation`. Keep changes reviewable and do not merge to `main` without review and explicit readiness.
