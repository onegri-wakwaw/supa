# Repository Structure Audit — M4 Baseline

- Audit date: 2026-12-06
- Repository: `onegri-wakwaw/supa`
- Audited ref: `feat/m4-native-android`
- Audited commit: `0cb1f3b25da692396fe5e27424d0d2de8591a4aa`
- Status: baseline inventory; no source files moved by this audit.

## Executive summary

The repository already contains several top-level architectural areas, but the implementation is not yet aligned with the agreed target layout. The largest mismatch is the backend: platform core is one flat Django app, while business modules, integration adapters, and shared infrastructure do not yet have dedicated top-level boundaries. The web presentation assets are nested in the Django web app. Android has package-level feature areas inside a single app module, but no explicit `core/` and `feature/` source boundaries.

This is a structural audit, not a judgment that every currently empty target directory should be created immediately. Directories will be introduced when they have owned code/contracts, not as decorative placeholders.

## Observed repository structure

Top-level entries at the audited ref:

- `.github/`, `AGENTS.md`, `README.md`, `.editorconfig`, `.gitignore`, `.env.example`
- `backend/`
- `android/`
- `contracts/`
- `firmware/`
- `infrastructure/`
- `docs/`
- `compose.yaml`, `pyproject.toml`

### Backend

Observed:

- `backend/config/` contains Django project configuration.
- `backend/platform_core/` contains models, API, authentication, authorization, context, middleware, persistence, services, migrations, management commands, and tests in one Django app/package.
- `backend/webapp/` contains Django web views, URL configuration, app config, templates, static CSS, and tests.
- There is no `backend/modules/`, `backend/integrations/`, or `backend/shared/` at this baseline.

Impact:

- Platform-core domain ownership is not explicit in the filesystem.
- Future business modules and hardware/provider adapters have no dedicated implementation roots.
- Shared technical primitives are mixed into the platform-core app.
- Web presentation resources are coupled to the Python webapp package path.

### Android

Observed:

- `android/app/` is one Gradle application module.
- Kotlin packages include `auth/`, `data/`, `notifications/`, `offline/`, `scanner/`, and `security/` under `com.supa.mobile`.
- No explicit `core/` or `feature/` package roots exist yet.

Impact:

- The current single Gradle module is acceptable for the foundation stage, but package ownership should become explicit before feature growth.
- A Gradle multi-module split is not required merely to satisfy the directory blueprint.

### Contracts, firmware, gateways, infrastructure, tests

Observed:

- `contracts/` exists but has only its README at this baseline.
- `firmware/` exists but has only its README at this baseline.
- `infrastructure/` contains MQTT broker configuration and PostgreSQL runtime-role setup, with a README.
- No root `gateways/` directory exists.
- Tests are colocated under Django apps and Android source sets; no root `tests/` exists.

Impact:

- Contracts need explicit versioned API/event/MQTT/device-protocol artifacts as their producers are implemented.
- Firmware and gateway directories should be populated when corresponding device/gateway deliverables exist.
- Colocated unit tests should remain close to implementation; root `tests/` is for cross-module integration, security, performance, and end-to-end suites, not a forced relocation of all tests.

## Target conformance decisions

1. Preserve the Django modular-monolith deployment. The directory split must not imply microservices.
2. Keep Django app labels and migration ownership stable during the first structural moves. Do not rewrite migration history just to rename directories.
3. Introduce platform-core domain packages incrementally, beginning with clear import boundaries and compatibility re-exports where needed.
4. Business capabilities belong under `backend/modules/<capability>/`; integrations/adapters belong under `backend/integrations/<provider-or-device-domain>/`; shared technical primitives belong under `backend/shared/`.
5. Keep Python web request handling in the Django webapp while moving presentation assets to the root `web/` layout only when settings, template discovery, static collection, and tests are updated together.
6. Keep Android as one Gradle application module initially. Introduce `core/` and `feature/` package boundaries before considering Gradle module extraction.
7. Add root `tests/` for cross-cutting suites while retaining fast unit tests beside their owning apps.
8. Do not create empty gateway, firmware, or module scaffolds without a real owner, contract, or implementation.
9. Preserve tenant isolation, RLS, authorization checks, migration behavior, API routes/schema, event semantics, idempotency, and offline safety.

## Migration order

1. Architecture records and baseline inventory (this change).
2. Platform-core package boundary design and dependency/import audit.
3. Safe platform-core decomposition with stable Django app label and migration paths.
4. Business module and integration package conventions; extract only code with clear domain ownership.
5. Web asset relocation and settings/test updates as one atomic slice.
6. Android package boundary organization without changing Gradle module count.
7. Contract artifacts, integration/gateway ownership, and root cross-cutting test suites as features become real.
8. Full regression, migration drift, PostgreSQL RLS, Android build/tests, and CI verification.

## Explicitly out of scope for this audit

- No source-code moves.
- No Django model or migration changes.
- No API, database schema, or permission changes.
- No business workflow redesign.
- No microservice extraction.
