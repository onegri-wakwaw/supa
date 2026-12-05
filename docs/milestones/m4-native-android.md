# M4 — Native Android Foundation

## User-visible outcome

A native Kotlin/Compose Android app presents a configurable sign-in entry point, supports the OIDC Authorization Code + PKCE client flow, and provides a tenant workspace selection shell. It establishes durable, tenant-scoped offline mutation primitives.

## Delivered foundation

- Android Gradle project with Kotlin, Compose, Material 3, JDK 17 and Android SDK 35.
- AppAuth Authorization Code + PKCE integration using the system browser and configurable OIDC discovery/client settings.
- AES-GCM encrypted authentication-state storage backed by Android Keystore.
- Retrofit/OkHttp HTTPS client with bearer-token and selected-tenant headers.
- Tenant and module API DTO contracts aligned to the current Django API response shape.
- Room-backed tenant-scoped mutation persistence, stable mutation/idempotency IDs, default-deny offline policy, ordered replay engine, and WorkManager scheduling.
- Compose sign-in and tenant selection shell.
- JVM tests for replay ordering, retry behavior, tenant queue isolation, and conflict recording.

## Security and offline guarantees

- No client secret is embedded in the APK.
- API base URL must use HTTPS.
- Tenant slug is only a selector; server membership and authorization remain authoritative.
- Authentication state is encrypted at rest using a Keystore-protected AES-GCM key.
- Offline queue is default-deny; unsupported actions cannot be queued.
- Retried mutations retain the same idempotency key.
- Conflict and transient failures are handled separately.
- No generic offline support for approvals, payments, or actuator commands.

## Integration blockers and explicit non-claims

- Django currently exposes DRF SessionAuthentication only; it is not an OAuth2/OIDC resource server.
- No OIDC provider/issuer has been selected or deployed.
- PKCE client wiring exists, but end-to-end sign-in against SUPA is not yet operational.
- The offline replay engine is implemented and unit tested; the initial worker transport is a retry-only placeholder until authenticated mutation endpoints and module-specific offline contracts are defined.
- This is a client foundation, not a complete business workflow app.

## Verification

CI compiles the Android debug application and runs local JVM unit tests. Backend CI and PostgreSQL RLS checks remain enabled.

## Follow-up required

1. Select/deploy an OIDC provider and register the public Android client.
2. Add Django JWT/OIDC token verification and bearer authentication with issuer, audience, signature, expiry, and revocation validation.
3. Add authenticated mutation transport and module-specific offline-safe operations only after API/idempotency/conflict contracts are reviewed.
4. Add emulator/instrumentation tests for browser redirect, token refresh, logout, tenant switching, and process recreation.
