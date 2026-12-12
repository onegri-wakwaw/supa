# Backend

Django modular-monolith application.

## M1 — Platform core

The executable Django project establishes global email-based human identity, tenant registry and multi-tenant membership, separate platform roles and tenant roles, server-validated tenant selection, and platform-controlled module catalog installation and tenant entitlements.

## M2 — Persistence and integration

PostgreSQL RLS, a restricted runtime role, tenant-scoped audit/idempotency/outbox/inbox persistence, API error envelopes, pagination, and OpenAPI contracts.

## M3 — Server-rendered web application

The web client uses Django Templates and Django authentication/session handling. Tailwind CSS v4 is compiled with the CLI from `web/` at build time; Node.js is not part of the deployed runtime. LumaFold tokens and component patterns are in `web/static/webapp/custom.css`, with `styles.css` as the Tailwind entry and `app.css` as generated static output. Bootstrap is not present in web assets or dependencies.

- `/` redirects to login or the active workspace.
- `/app/login/` and `/app/logout/` provide session authentication.
- `/app/tenants/switch/` lists only active tenant memberships (or active tenants for a platform administrator) and persists a server-validated selection.
- `/app/` is the workspace dashboard.
- `/app/settings/` displays settings registered by enabled module manifests.
- `/app/platform/` is restricted to platform administrators.
- `/api/v1/` remains the JSON API; API tenant selection continues to use the validated `X-Tenant-Slug` header rather than silently inheriting a browser session.

Module manifest navigation entries use `navigation: [{label, url_name, roles}]`; settings entries use `settings: [{label, description, url_name}]`. URL names are resolved through Django's URL resolver. A hidden menu item is not authorization: every module view/API must independently enforce tenant context, module entitlement, and role/permission requirements.

## Local setup

From the repository root:

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
npm --prefix web ci
npm --prefix web run build:css
python backend/manage.py migrate
python backend/manage.py createsuperuser
python backend/manage.py runserver
```

SQLite is the lightweight default for local development. Set `DJANGO_DB_ENGINE=django.db.backends.postgresql` and the `POSTGRES_*` variables to use PostgreSQL. For a PostgreSQL deployment, run migrations with the trusted owner/migration account and run the application using the restricted runtime role configured for M2.

## API

- `GET /api/v1/me/`
- `GET /api/v1/tenants/`
- `GET /api/v1/tenant/modules/` with an authorized `X-Tenant-Slug` header
- `POST /api/v1/devices/push-token/` registers/refreshes the authenticated user's FCM endpoint
- `DELETE /api/v1/devices/push-token/` revokes only the authenticated user's FCM endpoint
- OpenAPI schema: `/api/schema/`
- Swagger UI: `/api/docs/`

Push device tokens are global identity records, not tenant records. The API stores a SHA-256 fingerprint for uniqueness, never returns the raw token, and transfers token ownership to the currently authenticated account when a device changes account. The M4 API only registers/revokes endpoints; the outbox-driven FCM sender and harvest-availability recipient resolver are M6/M8 scope.

Authentication uses Django sessions for the server-rendered web client and Authentik OIDC bearer tokens for native/API clients. The API validates RS256 signatures against the configured JWKS, exact issuer, audience, expiry, issued-at time, and explicit issuer/subject-to-SUPA-user mapping. Bearer authentication runs before tenant middleware binds transaction-local PostgreSQL RLS context. Configure the provider using `docs/security/authentik-setup.md`. Web-browser OIDC SSO and provider-wide logout remain separate follow-up work.

Business relationship and portal boundaries are specified in `docs/architecture/business-connectivity.md`. Buyer/supplier relationships do not create employee memberships and do not grant cross-tenant access.
