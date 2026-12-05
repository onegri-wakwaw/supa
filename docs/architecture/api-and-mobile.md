# API and Native Android Architecture

## API principles

- Prefix public endpoints with `/api/v1/`.
- Publish OpenAPI schemas and treat them as reviewable contracts.
- Use stable resource identifiers and consistent error envelopes.
- Validate input at boundaries; do not expose internal model fields by default.
- Apply authentication, tenant membership, module entitlement, and resource-level authorization on every request.
- Use pagination and bounded filtering for collections.
- Use idempotency keys for retryable state-changing requests.
- Include correlation IDs in logs and error responses without leaking secrets.
- Avoid leaking whether another tenant's private resource exists.

## Authentication

Web authentication may use secure Django sessions. Native Android should use OAuth2/OIDC Authorization Code with PKCE through a suitable identity provider or carefully designed first-party flow. No client secret is embedded in a distributed app. Token storage, refresh, revocation, logout, and device loss must be addressed before production.

## Tenant selection

The client may present the user's available tenant memberships and selected tenant. The server verifies the membership and permissions on every request. Client-side selected tenant state is not authoritative.

## Native Android layers

Suggested separation:
- **app:** application startup, dependency graph, navigation composition.
- **core/auth:** PKCE flow, secure token handling, session lifecycle.
- **core/network:** API client, serialization, interceptors, error mapping.
- **core/database:** Room entities, DAOs, migrations.
- **core/sync:** durable work queue, retry policy, idempotency, conflict handling.
- **core/designsystem:** shared components and tokens.
- **feature modules:** feature-owned screens, ViewModels, state, and navigation.

Use Jetpack Compose, ViewModel/StateFlow, repositories, use cases where they clarify domain actions, Room, WorkManager, and Navigation Compose. Avoid unnecessary abstraction for trivial presentation logic.

## Offline-first behavior

For each offline-capable resource define:
- which operations are allowed offline;
- client-generated stable mutation ID;
- idempotency key and retry policy;
- local pending/synced/failed state;
- conflict detection and resolution policy;
- server authority and reconciliation behavior;
- deletion/tombstone behavior.

Do not assume every feature can work offline. Financial approvals, security-sensitive changes, and actuator commands may require online authorization.

## Dynamic module navigation

The backend may return enabled module navigation metadata and permissions. The client only renders destinations compiled into that app version. The backend still authorizes each API call. A remote flag or hidden menu cannot install arbitrary client code or grant access.

## Accessibility and usability

Support loading, empty, offline, error, and permission-denied states. Keep navigation and critical actions usable on small screens. Do not make color the only status indicator.

## Required tests

API tests cover authentication, tenant selection, entitlement, permission, validation, pagination, idempotency, and error stability. Android tests cover auth lifecycle, tenant switching, offline queue replay, duplicate retry, conflict handling, and entitlement changes.
