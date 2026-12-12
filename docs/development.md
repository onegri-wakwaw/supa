# Local Development

## Prerequisites
- Git
- Python 3.12–3.14
- Docker Engine with the Compose plugin
- Android Studio only when working on the Android client

## Bootstrap
1. Copy `.env.example` to `.env`.
2. Start local dependencies with `docker compose up -d` and load the environment in your shell: `set -a; . ./.env; set +a`.
3. Create a virtual environment and install backend tooling:

   ```bash
   python -m venv .venv
   . .venv/bin/activate
   python -m pip install -e ".[dev]"
   ```

4. Run schema migrations with the trusted local database owner account. The application should use the restricted runtime account, not the owner:

   ```bash
   POSTGRES_APP_USER="$POSTGRES_USER" POSTGRES_APP_PASSWORD="$POSTGRES_PASSWORD" \
     python backend/manage.py migrate
   ```

   Forgetting the override makes `migrate` connect as `supa_runtime`, and PostgreSQL rejects the first schema change with `permission denied for schema public`. `manage.py` checks the connected role before applying migrations and fails fast with an actionable message instead:

   ```
   Refusing to apply migrations as PostgreSQL role 'supa_runtime': the role cannot
   create objects in schema "public", so the migration would fail with 'permission
   denied for schema public'.
   ```

   Read-only invocations such as `migrate --plan`, `migrate --check`, and `migrate --help` are never blocked, and non-PostgreSQL engines are skipped.

5. Start the application using the restricted account configured in `.env`:

   ```bash
   python backend/manage.py runserver 127.0.0.1:8765
   ```

   The project automatically enables Django's development static-files handler for
   the `runserver` command, even when `DJANGO_DEBUG=false`. This does not change
   `DEBUG` or production static-file serving. Use `--nostatic` to disable the
   development handler explicitly. Do not expose Django's development server to
   untrusted networks. Outbound email is captured by Mailpit; see
   [Email in development](#email-in-development).

6. Run checks:

   ```bash
   ruff check backend
   python -m compileall -q backend
   python backend/manage.py check
   python backend/manage.py makemigrations --check --dry-run
   pytest -c backend/pytest.ini backend/platform_core/tests
   ```

   `pytest` creates and drops a test database, so it also needs the owner override from step 4: `POSTGRES_APP_USER="$POSTGRES_USER" POSTGRES_APP_PASSWORD="$POSTGRES_PASSWORD" pytest ...`. The restricted runtime role cannot create databases.

Do not use the migration/owner account as the deployed application account. The default Compose bootstrap creates `supa_runtime` with no superuser, CREATEDB, CREATEROLE, or BYPASSRLS privileges. The app should use `POSTGRES_APP_USER=supa_runtime` and `POSTGRES_APP_PASSWORD`.

## Local services
- PostgreSQL: `localhost:5432`
- Redis: `localhost:6379`
- MQTT: `localhost:1883`
- Mailpit SMTP: `127.0.0.1:1025`
- Mailpit web inbox: `http://127.0.0.1:8025`

The Compose MQTT listener permits anonymous connections for local development only. Do not expose it to an untrusted network. Production must use TLS, authentication, and per-device topic ACLs.

## Email in development

Compose runs Mailpit as a local SMTP sink. Django sends with the `.env` defaults (`DJANGO_EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend`, `DJANGO_EMAIL_HOST=127.0.0.1`, `DJANGO_EMAIL_PORT=1025`, TLS/SSL disabled), so verification emails appear in the web inbox at `http://127.0.0.1:8025` with rendered HTML and clickable links. No email leaves the machine.

If the inbox is unavailable or the link was lost, print a fresh link for a registration that is still awaiting verification:

```bash
python backend/manage.py registration_verification_link owner@example.com
```

The command refuses to run when `DEBUG` is false, because a verification link activates the applicant account. Use `--base-url` to override the origin; otherwise it takes `SUPA_PUBLIC_BASE_URL` and falls back to `http://127.0.0.1:8765`.

Deployed environments must not use Mailpit: provide a real SMTP relay and credentials through deployment secrets.

The PostgreSQL init script runs only when the data directory is initialized for the first time. If a persistent volume predates the runtime-role setup, create the role and grants manually; do not delete a volume containing data you need.

## API documentation
- OpenAPI schema: `http://localhost:8000/api/schema/`
- Swagger UI: `http://localhost:8000/api/docs/`

## Stop services
Run `docker compose down`. Add `-v` only when intentionally deleting local database and broker data.
