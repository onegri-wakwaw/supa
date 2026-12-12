# SUPA Web UI — Landing Page & Platform Admin Portal

Status: implemented on branch `feat/m5.2.1-phase-a-esp32-poc`.

## 1. Architecture

- **Backend:** Django templates + server-rendered views. Tailwind CSS v4 is compiled at build time with the CLI in `web/`; Node.js is not part of the deployed runtime. The source entry is `web/static/webapp/styles.css`, the LumaFold component/token layer is `custom.css`, and `app.css` is generated. The audit found no Bootstrap stylesheet, package, script, plugin, or Bootstrap class dependency in the application.
- **Behaviour:** a small progressive-enhancement script (`web/static/webapp/platform.js`) retains sidebar collapse, password visibility, login loading feedback, destructive-action confirmation, and enrollment expiry countdown, and adds persisted theme switching.

- **Data access:** every mutation goes through the existing platform service layer
  (`register_device`, `approve_tenant`, `create_tenant`, `transition_tenant_status`,
  `create_enrollment_authorization`, `transition_device_lifecycle`,
  `release_device_assignment`, `reassign_device`, `revoke_device_credential`). Templates and
  JavaScript never contain business logic and never touch the database.
- **Tenant isolation:** device/credential/intent/audit tables use PostgreSQL RLS (`FORCE`). The
  portal reads platform-wide data by iterating tenants inside `tenant_database_scope(...)`, and
  reads a known device inside `device_row_scope(...)`. No RLS bypass is introduced.
- **Templates:** `web/templates/webapp/` (`landing.html`, `login.html`, `base.html`) and
  `web/templates/webapp/platform/` (portal pages). Static files live under `web/static/webapp/`.

### Routes
| Route | Name | Purpose |
|---|---|---|
| `/` | `home` | Public landing page (200 anonymous); redirects signed-in users. |
| `/app/login/` | `webapp:login` | Login (`PortalLoginView` + `SUPALoginForm`). |
| `/app/logout/` | `webapp:logout` | POST-only logout. |
| `/app/` | `webapp:dashboard` | Tenant workspace dashboard for the selected tenant. |
| `/app/platform/` | `webapp:platform-console` | Portal overview. |
| `/app/platform/tenants/…` | `platform-tenants`, `platform-tenant-*` | Tenant management. |
| `/app/platform/devices/…` | `platform-devices`, `platform-device-*` | Device registry. |
| `/app/platform/enrollment/` | `platform-enrollment` | Enrollment & issuance. |
| `/app/platform/credentials/` | `platform-credentials` | Credential metadata. |
| `/app/platform/audit/` | `platform-audit` | Read-only audit log. |

## 2. Authentication / login flow

- DRF uses `OIDCBearerAuthentication` (API bearer tokens) and Django `SessionAuthentication`.
  The browser UI uses **Django sessions** (`SessionMiddleware`, `AuthenticationMiddleware`).
- `LOGIN_URL = webapp:login`. `PortalLoginView` uses `SUPALoginForm` (email + password) and, on
  success, sends platform administrators to `/app/platform/`, others to the workspace. `next` is
  validated by Django's `get_redirect_url()` (no open redirect).
- **Root cause of the earlier `POST /app/login/` = 403 then API = 401:**
  - The 403 was Django **CSRF protection**: a login POST without the `csrftoken` cookie and a
    matching `csrfmiddlewaretoken` (or `X-CSRFToken` header) is rejected. This is correct behaviour,
    not an app bug. Reproduced: `Client(enforce_csrf_checks=True).post("/app/login/")` → **403**;
    with the token → **200** (form re-render on bad credentials).
  - The 401 was the API correctly rejecting an unauthenticated request because no session had been
    established (the login never succeeded). `GET /api/v1/platform/tenants/` without a session
    returns **401** by design.
  - A browser submitting the rendered form (which includes `{% csrf_token %}`) succeeds. Agent/curl
    callers must perform the CSRF handshake (GET login → read `csrftoken` → POST with the token),
    exactly as `infrastructure/a3-lab/authorize-device.py` already does.
- CSRF, permissions, and session settings are unchanged. Cookies become `Secure` under the isolated
  HTTPS reverse proxy (`DJANGO_TRUST_X_FORWARDED_PROTO=true`).
- Login errors are generic (`Email atau kata sandi tidak sesuai.`) and identical for unknown and
  existing accounts (no enumeration).

## 3. Platform Admin permission matrix

All portal views use `platform_admin_required` (authenticated + `is_platform_admin` = superuser or
`platform_admin` role). Backend service checks remain authoritative.

| Capability | Platform Admin | Tenant Admin |
|---|---|---|
| View platform overview / all tenants | ✅ | ⛔ (403) |
| Create tenant (pending) | ✅ | ⛔ |
| Activate / suspend / close tenant | ✅ | ⛔ |
| Register device (platform-wide) | ✅ | tenant-scoped only via existing service |
| Device lifecycle / release / reassign | ✅ | ⛔ in portal |
| Create enrollment authorization | ✅ | ⛔ |
| View/revoke credentials | ✅ | ⛔ in portal |
| Read platform audit | ✅ | ⛔ in portal |
| Tenant workspace (dashboard/settings) | ✅ | ✅ (own tenant) |

UI hiding is **not** a security boundary: every action re-checks permission and RLS in the backend.

## 4. Tenant Registration Flow (platform admin only)

Tenant registration is available only to platform admins (superuser or `platform_admin` role). The
public landing page and tenant workspace do not expose a tenant creation form; the flow goes through
the Platform Admin Portal.

Steps:

1. Log in with a platform admin account (login success sends platform admins to
   `/app/platform/`).
2. Open the Platform Admin Portal at `/app/platform/` and navigate to **Tenant →** (or directly
   open `/app/platform/tenants/new/`).
3. Fill the tenant creation form (`GET /app/platform/tenants/new/`):
   - **Nama tenant** (required, max 180 characters).
   - **Slug** (required, max 80 chars; lowercase letters, digits, and hyphens only; must match
     `[a-z0-9](?:[a-z0-9-]*[a-z0-9])?`).
4. Submit. The tenant is created with status **pending** and a flash message confirms
   `Tenant '<name>' dibuat dengan status pending.` The response redirects to the tenant detail
   page (`/app/platform/tenants/<uuid>/`).
5. Activate the tenant: on the tenant detail page there is a form "Aktifkan" that posts to
   `/app/platform/tenants/<uuid>/approve/`. After activation the tenant status becomes
   **active**.

Notes:

- Creation goes through `create_tenant` service (`backend/platform_core/tenants/services.py`):
  requires platform-admin actor, validates name (1-180 chars) and slug pattern, rejects duplicate
  slugs, creates the tenant as `PENDING`, and records an `AuditEvent` with action
  `tenant.created`.
- Approval goes through `approve_tenant` service and records the tenant as `ACTIVE`.
- The create form requires CSRF; the approve form also requires CSRF (the browser includes the
  token automatically).
- Non-admin users who try to open `/app/platform/tenants/new/` are redirected to login or get
  permission-denied by `platform_admin_required`.

Verified end-to-end (curl with CSRF handshake, as documented in §2):
login → `GET /app/platform/tenants/new/` (200 form) → POST with `name` and `slug` →
302 to tenant detail (tenant pending) → POST approve → 302, tenant active.

## 5. Menu / functionality matrix

| Menu | Reads | Actions |
|---|---|---|
| Overview | tenant totals, device/credential/intent counts, recent audit | — |
| Tenant | list/search/filter/paginate, detail, entitlements, audit | create, approve/activate, suspend, close |
| Device Registry | list/search, detail, assignments, capabilities, intents | register, lifecycle transitions, release, reassign |
| Enrollment & Issuance | eligible devices, authorizations, intents | create 15-min authorization (token shown once) |
| Credential | list/filter metadata (status, validity, fingerprint) | revoke |
| Audit Log | filter by tenant/action/actor, paginate | read-only |

## 6. Tenant workspace dashboard

The first increment of the Miselium-to-SUPA web port replaces the placeholder workspace page with a
SUPA-native operational dashboard. It reuses the presentation language of the Miselium dashboard but
reads **only** SUPA-owned, tenant-scoped records; no Miselium domain model, Alpine, or HTMX is introduced. The LumaFold/Tailwind stylesheet is shared with the rest of the server-rendered web UI.

- **Context builder:** `backend/webapp/tenant_dashboard.py` builds the dashboard context from
  `Tenant`, `Membership`, `DeviceAssignment`, the request's `enabled_modules`, and `AuditEvent`.
  It makes no authorization decisions — middleware already resolved the tenant, membership, module
  entitlements, and platform role.
- **Route:** `GET /app/` (`webapp:dashboard`) redirects to the workspace selector when no tenant is
  active. The selected tenant comes from the session and is validated by middleware.
- **Metrics:** enabled module count, active member count, active device assignment count, and tenant
  status.
- **Workspace checklist:** four readiness steps (active workspace, administrator, team, operational
  modules). Rendered only for tenant administrators and platform administrators; completion is derived
  from real state and changes nothing.
- **Recent activity:** paginated `AuditEvent` rows (8 per page) with a `q` filter over action, actor
  email, and resource type. Queries stay inside the tenant scope established by middleware, and RLS
  remains enabled.
- **Templates/styles:** `web/templates/webapp/dashboard.html`, the shared layout, and `web/static/webapp/custom.css` use the LumaFold design system. Tailwind scans templates for semantic theme utilities; `app.css` is generated from `styles.css` and checked into the static tree for deployment.
- **Responsive/theme/accessibility:** the workspace uses a desktop rail and 12-column work area, tablet reflow, and a touch-sized bottom dock on narrow screens; contextual sections stack below the primary content. Light/dark semantic CSS variables match the LumaFold palette. The explicit choice is stored in `localStorage` and applied in the document head to prevent theme flash; first visit follows the system preference. Focus visibility and `prefers-reduced-motion` are respected.


Tests live in `backend/webapp/test_tenant_dashboard.py` and cover metric derivation, cross-tenant
exclusion of modules/devices/audit rows, activity filtering, checklist visibility for tenant vs plain
members vs platform administrators.

## 7. Running and testing

`DEBUG` defaults to `false`, so the loopback Django server does not serve static files on its own and
rejects the reverse-proxy hostname unless it is explicitly allowed. Compile Tailwind assets from `web/`
before starting the server, then use the same environment `infrastructure/a3-lab/start-api.sh` uses:

```bash
npm --prefix web ci
npm --prefix web run build:css
set -a; . ./.env; set +a
export DJANGO_DB_ENGINE=django.db.backends.postgresql
export DJANGO_DEBUG=false
export DJANGO_ALLOWED_HOSTS="supa-api.home.arpa,localhost,127.0.0.1,testserver"
export DJANGO_TRUST_X_FORWARDED_PROTO=true
export POSTGRES_HOST="${POSTGRES_HOST:-127.0.0.1}"
.venv/bin/python backend/manage.py runserver 127.0.0.1:8000 --insecure
```

- `--noreload` is **not** required; omit it and the dev server autoreloads on change.
- `--insecure` serves `web/static/` while `DEBUG=false`. Static files are served by Django behind the
  Caddy proxy (Caddy only reverse-proxies; it has no `file_server`).
- `DJANGO_ALLOWED_HOSTS` must contain the Caddy hostname (`supa-api.home.arpa`), otherwise Django
  answers `400 Bad Request` (DisallowedHost) for HTML routes while static assets still load.
- `DJANGO_TRUST_X_FORWARDED_PROTO=true` makes the session/CSRF cookies `Secure` and lets Django verify
  the CSRF `Origin` for HTTPS posts through the proxy.

Verified end-to-end through `https://supa-api.home.arpa:8443` with this setup:

| Request | Result |
|---|---|
| `GET /` | 200 (landing page) |
| `GET /app/login/` | 200 (login page) |
| `GET /static/webapp/app.css` | 200 |
| `GET /api/schema/` | 200 |
| `POST /app/login/` without CSRF token | 403 |
| `POST /app/login/` with CSRF token, bad credentials | 200, generic error, no traceback |
| `GET /app/platform/` anonymous | 302 → `/app/login/` |

```bash
# Static checks
.venv/bin/python backend/manage.py check
.venv/bin/ruff check backend

# Tests (disposable test DB; never the live application data)
POSTGRES_APP_USER="$POSTGRES_USER" POSTGRES_APP_PASSWORD="$POSTGRES_PASSWORD" \
  .venv/bin/pytest -c backend/pytest.ini backend/webapp/test_platform_portal.py backend/webapp/test_webapp.py backend/webapp/test_tenant_dashboard.py -q
```

## 8. Visual evidence

Rendered HTML snapshots (anonymous, no auth required) are stored in `docs/ui/evidence/`:
- `landing.html` — public landing page (`GET /` → 200).
- `login.html` — login page (`GET /app/login/` → 200).

The Platform Admin portal requires an authenticated session, so it is verified by automated tests
(`backend/webapp/test_platform_portal.py` asserts 200 and real content for the overview, tenants,
devices, enrollment, credentials, and audit pages).

The tenant workspace dashboard was rendered from a disposable SQLite demo database (synthetic tenant,
module, device, and audit data) in a headless Chromium session. The browser automation lived outside
the repository; no Node build pipeline was added to the application.

- `tenant-dashboard-desktop.png` — populated dashboard at 1440 px.
- `tenant-dashboard-mobile.png` — same dashboard at 390 px.
- `tenant-dashboard-checklist.png` — new workspace with 3 of 4 checklist steps complete and the
  empty-module state.

Suggested capture:

```bash
# after signing in as a tenant administrator in a browser, capture /app/
```

## 9. Known limitations

- Audit-log pagination currently does not re-append the audit filters to page links.
- Reassignment is exposed but the service requires the previous assignment to be released first;
  the UI surfaces the service error otherwise.
- No screenshots (PNG) of the platform admin portal were captured in this environment; see §8. The
  tenant workspace dashboard screenshots in §8 come from a disposable demo database.
- The dev server must be started with the environment shown in §7; without `DJANGO_ALLOWED_HOSTS`
  it answers `400` for requests arriving through the Caddy hostname.