# Android

Native Android client implemented in Kotlin and Jetpack Compose. This is a native application, not a WebView wrapper.

## Architecture

- AppAuth Authorization Code + PKCE integration and AES-GCM encrypted authentication state backed by Android Keystore.
- Retrofit/OkHttp HTTPS API client and tenant/module DTOs.
- Room persistence for pending mutations, default-deny offline policy, stable idempotency keys, replay engine, and WorkManager scheduling.
- Firebase Cloud Messaging for push token registration and notification receiving.
- CameraX and on-device ML Kit QR-only scanning.
- Camera and notification permissions are requested only when the related feature is enabled.
- Future feature screens remain independently owned; business workflows are not duplicated in this foundation.

The first increment uses a single Gradle application module with package boundaries. Split into Gradle feature modules when ownership and build/test cost justify it.

## Toolchain

- Android Gradle Plugin 9.5.1 with built-in Kotlin (KGP 2.4.21), Compose compiler plugin 2.4.21, KSP 2.3.15, Gradle 9.9.3, JDK 17
- Android SDK 36 / Build Tools 36.0.0 (AGP 9.6 supports up to API 37; this repo uses the latest stable SDK platform), minSdk 26, targetSdk 35
- Use Android Studio Meerkat 2024.3.1 or newer, install the Android 17 (Cinnamon Bun) Preview SDK Platform from Tools > SDK Manager, and update Android Studio before syncing if the IDE reports an unsupported AGP version
- Jetpack Compose Material 3
- AppAuth 0.11.1
- Retrofit/OkHttp, Room, WorkManager
- Firebase Messaging (Firebase BoM), CameraX, ML Kit Barcode Scanning

No Node.js, npm, JavaScript frontend build system, or WebView shell is used.

## Configuration

Provide these Gradle properties or environment variables; do not commit credentials:

| Variable | Purpose |
|---|---|
| SUPA_API_BASE_URL | HTTPS API base URL ending in slash |
| SUPA_OIDC_DISCOVERY_URL | OIDC discovery document |
| SUPA_OIDC_CLIENT_ID | Public native-app client ID |
| SUPA_FIREBASE_API_KEY | Firebase Android app API key |
| SUPA_FIREBASE_APP_ID | Firebase Android app ID |
| SUPA_FIREBASE_PROJECT_ID | Firebase project ID |
| SUPA_FIREBASE_SENDER_ID | Firebase project number / sender ID |

Register an Android app in Firebase with package name `com.supa.mobile`. These values are public client configuration, not service-account credentials. Never put Firebase Admin JSON, private keys, or an OIDC client secret in the APK.

Redirect URI: `com.supa.mobile:/oauth2redirect`. Register it exactly with the identity provider.

Example:

```bash
cd android
SUPA_API_BASE_URL=https://api.example.test/ \
SUPA_OIDC_DISCOVERY_URL=https://identity.example.test/.well-known/openid-configuration \
SUPA_OIDC_CLIENT_ID=supa-android \
SUPA_FIREBASE_API_KEY=... \
SUPA_FIREBASE_APP_ID=... \
SUPA_FIREBASE_PROJECT_ID=... \
SUPA_FIREBASE_SENDER_ID=... \
gradle testDebugUnitTest assembleDebug --no-daemon
```

## Push notifications

- On Android 13+, the user grants notification permission when enabling notifications.
- The app registers its FCM token through authenticated `POST /api/v1/devices/push-token/`.
- Token rotation re-registers the token. Logout calls authenticated `DELETE /api/v1/devices/push-token/` before local session removal.
- The API stores token fingerprints and never returns raw tokens.
- Notification tap payloads are navigation hints only; fetch current offer/order details from the API after authorization.

The M4 client and token registry are in place. Live harvest availability delivery still requires the M6 backend FCM Admin worker and M8 buyer relationship/availability event integration. Firebase Admin credentials belong only in backend secret configuration.

## QR scanner and camera

- The scanner opens a CameraX preview and uses ML Kit on-device QR detection.
- CAMERA permission is requested only when the user opens scanning.
- Scanned content is displayed as untrusted payload; the scanner does not execute a command or mutate stock.
- M8 will add the versioned SUPA QR reference resolver and role-authorized resource navigation.
- Photo capture and private media upload are separate workflows and will be introduced with quality/fulfilment use cases.

## Authentication integration boundary

AppAuth uses the system browser and Authorization Code + PKCE. Authentication state is encrypted with AES-GCM using a Keystore-protected key. AppAuth manages token refresh state.

Backend bearer integration is implemented for Authentik: Django validates RS256 JWT access tokens against the configured issuer, audience, and JWKS, then resolves the issuer/subject pair to an explicitly linked SUPA user. Bearer authentication is performed before tenant middleware binds PostgreSQL RLS context. The Android client is configured through the OIDC discovery URL and public client ID; deployment still requires an Authentik provider, exact redirect URI, environment configuration, and explicit account linking. See `docs/security/authentik-setup.md`.

## Tenant selection

- Memberships are requested from `GET /api/v1/tenants/`.
- The selected tenant slug is local selector state, not authorization.
- Tenant-scoped API calls send `X-Tenant-Slug`; the server must revalidate membership and RLS.
- A tenant switch must invalidate stale module/cache state before reloading data.

## Offline mutation contract

- Room stores tenant slug, method, API path, encrypted payload, stable mutation ID/idempotency key, timestamp, retry count, and state.
- Offline operations are default-deny. A module must register an operation as offline-safe before it can be queued.
- Replay is tenant-scoped and ordered. Retries retain the same idempotency key; transient failure stops later mutations from overtaking.
- Conflicts and permanent failures remain distinct.
- WorkManager schedules network-constrained replay.
- Payments/approvals, security changes, and actuator commands remain online-only unless separately reviewed.

The replay engine is implemented and tested as a domain component. The initial worker transport remains a retry-only safe placeholder until authenticated mutation endpoints and module-specific offline policies are defined.

## M5.2.1 A4 BLE Security 2 test preparation

The Android app currently has no BLE provisioning client. Do not treat its presence as ESP-IDF Unified Provisioning support. Before any A4 PoP-bearing test, select/review a client whose Security 2 implementation does not log, persist, or expose the PoP; the previously reviewed Espressif Android `lib-2.4.4` path remains held pending a source-level logging review/remediation. Never use production PoP, Wi-Fi credentials, CA material, or enrollment tokens.

A4 acceptance is a physical Android 17 + ESP32 interoperability test, not an emulator/build check. Record Android build/API level, device and firmware/profile revisions, isolated disposable PoP and network use (without recording the PoP value), and the observed outcomes: correct PoP establishes the authenticated provisioning session; incorrect PoP is rejected without credential provisioning. Verify logcat and app storage contain no PoP, Wi-Fi password, certificate private key, or bearer token. No such physical run is claimed by this repository change, and no Android provisioning integration has been implemented.

## Build and test

```bash
gradle testDebugUnitTest
gradle assembleDebug
```
