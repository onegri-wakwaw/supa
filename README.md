# SUPA

Foundation scaffold for a modular, multi-tenant platform built around Django, native Android (Kotlin), ESP32 IoT devices, and attendance-device integrations.

## Project status

This repository is at the architecture-foundation stage. The initial scaffold deliberately establishes boundaries, contracts, documentation, and local development conventions without prematurely implementing business workflows.

## Architecture direction

- **Backend:** Django modular monolith, with independently bounded business modules.
- **Tenancy:** shared PostgreSQL database with explicit tenant context and row-level security (RLS).
- **API:** versioned REST API with OpenAPI contracts.
- **Android:** native Kotlin application; Jetpack Compose UI.
- **IoT:** ESP32 devices communicating through MQTT.
- **Attendance hardware:** adapter/gateway boundary for vendor-specific devices.
- **Operations:** container-first local development; observable and testable foundations.

## Development

See [docs/README.md](docs/README.md) for the architecture documentation map and [docs/architecture/overview.md](docs/architecture/overview.md) for the initial system boundaries.

The active scaffold is developed on `feat/architecture-foundation`. The default branch is kept to the repository bootstrap commit until the foundation is reviewed.
