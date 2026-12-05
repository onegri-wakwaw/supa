# Android

Native Android client implemented in Kotlin and Jetpack Compose. This is a native application, not a WebView wrapper.

## Architecture

- Application composition and Compose workspace shell.
- AppAuth Authorization Code + PKCE integration.
- AES-GCM encrypted authentication state backed by Android Keystore.
- Retrofit/OkHttp HTTPS API client and tenant/module DTOs.
- Room persistence for pending mutations.
- Default-deny offline policy, stable idempotency keys, replay engine, and WorkManager scheduling.
- Future feature screens remain independently owned; business workflows are not duplicated in this foundation.

The first increment uses a single Gradle application module with package boundaries. Split into Gradle feature modules when ownership and build/test cost justify it.

## Toolchain

- Android Gradle Plugin 8.9.2, Kotlin 2.1.20, JDK 17
- Android SDK 35, minSdk 26
- Jetpack Compose Material 3
- AppAuth 0.11.1
- Retrofit/OkHttp, Room, WorkManager

No Node.js, npm, JavaScript frontend build system, or WebView shell is used.

## Configuration

Provide these Gradle properties or environment variables; do not commit credentials:

| Variable | Purpose |
|---|---|
| SUPA_API_BASE_URL | HTTPS API base URL ending in slash |
| SUPA_OIDC_DISCOVERY_URL | OIDC discovery document |
| SUPA_OIDC_CLIENT_ID | Public native-app client ID |

Redirect URI: com.supa.mobile:/oauth2redirect. Register it exactly with the identity provider. Never embed a client secret in the APK.

Example:

    cd android
    SUPA_API_BASE_URL=https://api.example.test/ SUPA_OIDC_DISCOVERY_URL=https://identity.example.test/.well-known/openid-configuration SUPA_OIDC_CLIENT_ID=supa-android gradle assembleDebug

## Authentication integration boundary

AppAuth uses the system browser and Authorization Code + PKCE. Authentication state is encrypted with AES-GCM using a Keystore-protected key. AppAuth manages token refresh state.

Backend bearer integration is implemented for Authentik: Django validates RS256 JWT access tokens against the configured issuer, audience, and JWKS, then resolves the issuer/subject pair to an explicitly linked SUPA user. Bearer authentication is performed before tenant middleware binds PostgreSQL RLS context. The Android client is configured through the OIDC discovery URL and public client ID; deployment still requires an Authentik provider, exact redirect URI, environment configuration, and explicit account linking. See `docs/security/authentik-setup.md`.

## Tenant selection

- Memberships are requested from GET /api/v1/tenants/.
- The selected tenant slug is local selector state, not authorization.
- Tenant-scoped API calls send X-Tenant-Slug; the server must revalidate membership and RLS.
- A tenant switch must invalidate stale module/cache state before reloading data.

## Offline mutation contract

- Room stores tenant slug, method, API path, encrypted payload, stable mutation ID/idempotency key, timestamp, retry count, and state.
- Offline operations are default-deny. A module must register an operation as offline-safe before it can be queued.
- Replay is tenant-scoped and ordered. Retries retain the same idempotency key; transient failure stops later mutations from overtaking.
- Conflicts and permanent failures remain distinct.
- WorkManager schedules network-constrained replay.
- Payments/approvals, security changes, and actuator commands remain online-only unless separately reviewed.

The replay engine is implemented and tested as a domain component. The initial worker transport remains a retry-only safe placeholder until authenticated mutation endpoints and module-specific offline policies are defined.

## Build and test

    gradle testDebugUnitTest
    gradle assembleDebug
