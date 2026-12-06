# M4 — Native Android Foundation

## User-visible outcome

A native Kotlin/Compose Android app provides OIDC Authorization Code + PKCE sign-in, tenant workspace selection, secure session storage, offline mutation primitives, push notification registration/receiving, and an on-demand QR scanner using the device camera.

## Delivered foundation

- Android Gradle project with Kotlin, Compose, Material 3, JDK 17 and Android SDK 35.
- AppAuth Authorization Code + PKCE integration using the system browser and configurable Authentik OIDC discovery/client settings.
- Django RS256 JWT bearer authentication with JWKS signature, issuer, audience, expiry, and issued-at validation.
- Explicit global identity mapping from OIDC issuer/subject to existing SUPA users; no unsafe email-based auto-linking.
- Bearer authentication before tenant middleware so the authenticated subject is bound to PostgreSQL RLS user/tenant context.
- AES-GCM encrypted authentication-state storage backed by Android Keystore.
- Retrofit/OkHttp HTTPS client with bearer-token and selected-tenant headers.
- Tenant and module API DTO contracts aligned to the current Django API response shape.
- Room-backed tenant-scoped mutation persistence, stable mutation/idempotency IDs, default-deny offline policy, ordered replay engine, and WorkManager scheduling.
- Firebase Cloud Messaging client initialization from build-time Firebase app configuration, authenticated push token registration, token refresh registration, and logout revocation.
- Backend `PushDevice` registry and authenticated register/revoke API. Raw tokens are not returned; token fingerprints are uniquely indexed and ownership follows the currently authenticated account.
- Native CameraX preview and on-device ML Kit QR-only scanner. Camera permission is requested only when scanning is opened.
- Notification permission is requested when the user enables notifications (Android 13+).
- Compose sign-in, tenant selection, QR scan entry point, and notification opt-in controls.
- Backend tests for push token registration, token ownership transfer, revocation isolation, and unauthenticated denial.

## Security and offline guarantees

- No OIDC client secret or Firebase Admin service credential is embedded in the APK.
- API base URL must use HTTPS.
- Tenant slug is only a selector; server membership and authorization remain authoritative.
- Authentication state is encrypted at rest using a Keystore-protected AES-GCM key.
- Offline queue is default-deny; unsupported actions cannot be queued.
- Retried mutations retain the same idempotency key.
- QR content is untrusted input. Scanning only displays/returns a payload; it does not approve, pay, reserve stock, actuate equipment, or commit a mutation.
- Push token records are global identity infrastructure. Recipient eligibility is resolved from tenant-scoped relationships by the server, not from the active mobile tenant.
- Logout attempts to revoke the current FCM token before local authentication state is cleared.
- No generic offline support for approvals, payments, or actuator commands.

## Integration blockers and explicit non-claims

- A live Authentik instance, provider registration, deployment secrets/environment values, and per-user issuer/subject linking are required before a real device can complete end-to-end login.
- Firebase Android app registration for package `com.supa.mobile` and the four client configuration values (`SUPA_FIREBASE_API_KEY`, `SUPA_FIREBASE_APP_ID`, `SUPA_FIREBASE_PROJECT_ID`, `SUPA_FIREBASE_SENDER_ID`) are required to obtain real FCM tokens.
- The backend token registry is implemented, but the FCM Admin sender/outbox delivery worker, buyer relationship recipient resolver, availability notification preferences, and actual harvest availability event producer are M6/M8 work. Therefore live harvest-stock push delivery is not claimed complete.
- The QR scanner currently returns the scanned raw payload to the UI. Versioned SUPA QR resolution/deep-link APIs and business actions are M8/M9 work; scanned content is not trusted.
- CameraX scanning is implemented; separate photo capture and private media upload will be introduced with fulfilment/quality workflows.
- The browser app continues to use Django sessions; browser OIDC SSO and provider-wide logout/revocation are not part of this Android/API integration.
- The offline replay engine is implemented and unit tested; the initial worker transport is a retry-only placeholder until authenticated mutation endpoints and module-specific offline contracts are defined.

## Verification

CI compiles the Android debug application and runs local JVM unit tests. Backend CI and PostgreSQL RLS checks remain enabled. Emulator tests for camera hardware, permission UX, FCM delivery, and OIDC redirect require a configured emulator/device and external service configuration.

## Deployment follow-up

1. Deploy Authentik, register the public Android provider, configure its signing key/scopes/redirect URI, and set the documented SUPA OIDC environment values.
2. Link each existing SUPA user to the exact Authentik issuer/subject pair using `link_oidc_identity`.
3. Register the Firebase Android app with package `com.supa.mobile`, then provide the four Firebase client configuration values as Gradle properties or environment variables at build time.
4. Configure Firebase Admin credentials only on the backend worker through a secret manager when M6 sender delivery is implemented.
5. Add emulator/instrumentation tests for browser redirect, token refresh, logout, tenant switching, process recreation, camera permission/scanning, and push receipt.
