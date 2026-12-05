# Authentik OIDC integration

SUPA uses Authentik as its OpenID Connect provider. Authentik proves the human identity; Django remains authoritative for SUPA accounts, tenant memberships, platform roles, and module entitlements.

## Create the Android application/provider

In Authentik, create an application with an OAuth2/OIDC provider:

- Application slug: `supa-android` (or another stable slug you choose).
- Client type: **Public**. Do not create or embed a client secret in the Android app.
- Authorization flow: Authorization Code.
- PKCE: required; use S256.
- Redirect URI (exact): `com.supa.mobile:/oauth2redirect`.
- Grant types: Authorization Code and Refresh Token.
- Scopes: `openid`, `profile`, `email`, and `offline_access`.
- Add the `offline_access` scope mapping to the provider so AppAuth can receive a refresh token.
- Select an asymmetric signing key/certificate for the provider. SUPA's API verifier accepts RS256 JWT access tokens and obtains public keys from JWKS.
- Keep the default per-provider issuer mode. Use the exact `issuer` value returned by the provider's discovery document.

Authentik's provider-specific discovery URL normally has this form:

```text
https://sso.example.com/application/o/supa-android/.well-known/openid-configuration
```

Read the discovery document and copy its exact `issuer` and `jwks_uri` values. The issuer is not necessarily the Authentik site root. Do not guess or construct either value.

## Configure Django

Set these environment variables on the SUPA API service:

```dotenv
SUPA_OIDC_ISSUER=https://sso.example.com/application/o/supa-android/
SUPA_OIDC_AUDIENCE=<the provider client ID>
SUPA_OIDC_JWKS_URL=https://sso.example.com/application/o/supa-android/jwks/
SUPA_OIDC_CLOCK_SKEW_SECONDS=30
```

Use the exact issuer and JWKS URL from discovery, even if your application slug differs from the example. The audience must match the `aud` claim in the access token issued for this API client. For a normal Authentik provider, use its client ID and verify the actual access token claims during deployment.

The API validates the JWT signature using the provider's JWKS and enforces RS256, issuer, audience, expiration, issued-at time, and subject. JWKS responses are cached for five minutes. Invalid or expired bearer tokens are rejected. Do not disable TLS verification or expose the API/issuer over plain HTTP in production.

## Link Authentik users to SUPA accounts

SUPA deliberately does **not** auto-create or auto-link accounts from an email claim. Email can change and must not become an implicit account takeover path.

1. Create or invite the human account in SUPA through the trusted platform administration process.
2. Complete an Authentik login for that person.
3. Obtain the OIDC `sub` for that user from the provider's UserInfo endpoint using the access token.
4. Link the exact issuer and subject to the existing SUPA email account using the trusted Django deployment shell/management command:

```bash
python backend/manage.py link_oidc_identity \
  --email person@example.com \
  --issuer 'https://sso.example.com/application/o/supa-android/' \
  --subject 'exact-sub-claim'
```

The issuer/subject pair is unique. A subject already linked to another SUPA user is rejected. This mapping identifies the global SUPA user; it grants no tenant membership or platform role.

## Configure the Android build

```bash
cd android
SUPA_API_BASE_URL=https://api.example.com/ \
SUPA_OIDC_DISCOVERY_URL=https://sso.example.com/application/o/supa-android/.well-known/openid-configuration \
SUPA_OIDC_CLIENT_ID='<public-client-id>' \
gradle testDebugUnitTest assembleDebug --no-daemon
```

The Android app uses AppAuth's system-browser Authorization Code + PKCE flow and requests `openid profile email offline_access`. It sends the access token as `Authorization: Bearer` and the selected tenant as `X-Tenant-Slug`. No client secret belongs in the APK.

## Tenant and web-session boundaries

The API verifies the bearer token before resolving the selected tenant and setting transaction-local PostgreSQL RLS context. Django then checks the user's active membership. The client-supplied tenant slug is only a selector. Tenant roles, platform roles, module entitlements, and business permissions remain database-backed.

Django session authentication remains enabled for the server-rendered web application. This milestone wires Authentik bearer authentication for the native/API client; a browser-based Authentik login/logout flow is a separate web SSO increment.

## Operational notes

- Keep Authentik discovery and JWKS endpoints reachable from the API container.
- Permit these machine-to-machine endpoints through reverse proxies/WAFs; do not put interactive browser challenges in front of discovery or JWKS.
- Rotate the Authentik signing key with an overlap period so cached and in-flight tokens can validate during key rollover.
- Authentik refresh-token issuance requires the `offline_access` scope mapping in addition to the requested scope.
- Current Android logout clears local SUPA authentication state. Provider-wide session logout/revocation and back-channel logout are not claimed by this integration.
