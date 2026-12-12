# SUPA Web UI — Landing Page & Platform Admin Portal

Status: implemented on branch `feat/m5.2.1-phase-a-esp32-poc`.

## 1. Architecture

- **Backend:** Django templates + server-rendered views. No Node.js, npm, React, Vue, Next.js, or
  frontend build pipeline. Styling is one custom stylesheet (`web/static/webapp/app.css`); behaviour
  is a small progressive-enhancement script (`web/static/webapp/platform.js`).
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

## 4. Menu / functionality matrix

| Menu | Reads | Actions |
|---|---|---|
| Overview | tenant totals, device/credential/intent counts, recent audit | — |
| Tenant | list/search/filter/paginate, detail, entitlements, audit | create, approve/activate, suspend, close |
| Device Registry | list/search, detail, assignments, capabilities, intents | register, lifecycle transitions, release, reassign |
| Enrollment & Issuance | eligible devices, authorizations, intents | create 15-min authorization (token shown once) |
| Credential | list/filter metadata (status, validity, fingerprint) | revoke |
| Audit Log | filter by tenant/action/actor, paginate | read-only |

## 5. Running and testing

`DEBUG` defaults to `false`, so the loopback Django server does not serve static files on its own and
rejects the reverse-proxy hostname unless it is explicitly allowed. Run it with the same environment
`infrastructure/a3-lab/start-api.sh` uses:

```bash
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
  .venv/bin/pytest -c backend/pytest.ini backend/webapp/test_platform_portal.py backend/webapp/test_webapp.py -q
```

## 6. Visual evidence

Rendered HTML snapshots (anonymous, no auth required) are stored in `docs/ui/evidence/`:
- `landing.html` — public landing page (`GET /` → 200).
- `login.html` — login page (`GET /app/login/` → 200).

The Platform Admin portal requires an authenticated session, so it is verified by automated tests
(`backend/webapp/test_platform_portal.py` asserts 200 and real content for the overview, tenants,
devices, enrollment, credentials, and audit pages). A PNG screenshot of the portal must be captured
from a signed-in browser session; no headless browser binary was available in this environment and
no Node build pipeline was added to the application. Suggested capture:

```bash
# after signing in as a Platform Admin in a browser, capture /app/platform/
```

## 7. Known limitations

- Dark theme not implemented (light theme only) to avoid extra complexity; the layout uses
  `prefers-reduced-motion` and high-contrast focus styles.
- Portal pagination preserves the tenant search/status filters, but audit-log pagination currently
  does not re-append the audit filters to page links.
- Reassignment is exposed but the service requires the previous assignment to be released first;
  the UI surfaces the service error otherwise.
- No screenshots (PNG) of the portal were captured in this environment (no browser binary); see §6.
- The dev server must be started with the environment shown in §5; without `DJANGO_ALLOWED_HOSTS`
  it answers `400` for requests arriving through the Caddy hostname.