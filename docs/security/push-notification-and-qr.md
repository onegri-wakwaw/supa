# Push Notifications, Camera, and QR Security

## Android client

- FCM is initialized only when all Firebase application configuration values are supplied at build time.
- The Android app does not contain a Firebase service-account credential or other server secret.
- The client registers its FCM token using the authenticated `POST /api/v1/devices/push-token/` endpoint.
- Token registration is global to the authenticated human identity, not tied to whichever tenant happens to be selected.
- Token rotation re-registers the token. Logout revokes the current token before clearing local authentication state.
- Android 13+ notification permission is requested at the point the user enables notifications, not on first app launch.
- The notification service uses a stable app notification channel and displays foreground notifications.
- A push payload is only a hint. The app fetches current data from SUPA after opening a notification.

## Backend token registry

`PushDevice` stores the current user, platform, encrypted-in-transit provider token, SHA-256 token fingerprint, optional device identifier, active state, and last-seen timestamp. The fingerprint is unique and indexed; the raw token is not used as a database index.

- `POST /api/v1/devices/push-token/`: authenticated upsert for the current identity.
- `DELETE /api/v1/devices/push-token/`: authenticated revocation limited to the current identity.
- Re-registering a token transfers ownership to the identity currently authenticated on that device, preventing notifications from continuing to target the previous account.
- The API never returns the raw token.
- Push device records are global identity infrastructure, not tenant business records; notification recipients are resolved from tenant-scoped relationships at dispatch time.

## Server delivery boundary

The FCM sender must run in a backend worker using Firebase Admin credentials supplied through a secret manager/environment injection. Never put service-account JSON in the repository or APK. The sender consumes outbox-backed notification intents, rechecks recipient eligibility, applies preferences/quiet hours, deduplicates delivery, and deactivates invalid tokens. A database transaction that publishes/changes harvest availability must not synchronously call FCM.

The M4 client and token registry do not claim that the harvest notification delivery worker or buyer relationship resolution is deployed. Those require the M6/M8 business-domain contracts.

## QR and camera

- Request CAMERA permission only when the scanner is opened.
- CameraX + on-device ML Kit detect QR symbols; raw QR data is treated as untrusted input.
- QR scan does not perform a write or bypass authorization. It may prefill a form or navigate to a detail route; the server must authorize the follow-up request.
- Do not embed personal data, bearer tokens, prices, tenant secrets, or mutation commands in QR codes.
- Use opaque, versioned resource references and server-side lookup.
- Photos are a separate camera workflow and must be uploaded to private storage with tenant-scoped metadata.

## Deployment values

Android build configuration accepts:
- `SUPA_FIREBASE_API_KEY`
- `SUPA_FIREBASE_APP_ID`
- `SUPA_FIREBASE_PROJECT_ID`
- `SUPA_FIREBASE_SENDER_ID`

These are Firebase client configuration values, not server credentials. Firebase console app registration and Android package name `com.supa.mobile` must match. Server-side FCM Admin credentials are configured separately and are intentionally not represented as Android build properties.
