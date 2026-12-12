# Local Development

## Prerequisites
- Git
- Python 3.12–3.14
- Docker Engine with the Compose plugin
- Node.js and npm for the build-time Tailwind CSS CLI (not a deployed runtime dependency)
- Android Studio only when working on the Android client

## Bootstrap
1. Copy `.env.example` to `.env`.
2. Start local dependencies with `docker compose up -d` and load the environment in your shell: `set -a; . ./.env; set +a`.
3. Create a virtual environment and install backend tooling, then build the static Tailwind stylesheet:

   ```bash
   python -m venv .venv
   . .venv/bin/activate
   python -m pip install -e ".[dev]"
   npm --prefix web ci
   npm --prefix web run build:css
   ```

4. Run schema migrations with the trusted local database owner account. The application should use the restricted runtime account, not the owner:

   ```bash
   POSTGRES_APP_USER="$POSTGRES_USER" POSTGRES_APP_PASSWORD="$POSTGRES_PASSWORD" \
     python backend/manage.py migrate
   ```

5. Start the application using the restricted account configured in `.env`:

   ```bash
   python backend/manage.py runserver
   ```

6. Run checks:

   ```bash
   ruff check backend
   python -m compileall -q backend
   python backend/manage.py check
   python backend/manage.py makemigrations --check --dry-run
   pytest -c backend/pytest.ini backend/platform_core/tests
   ```

Do not use the migration/owner account as the deployed application account. The default Compose bootstrap creates `supa_runtime` with no superuser, CREATEDB, CREATEROLE, or BYPASSRLS privileges. The app should use `POSTGRES_APP_USER=supa_runtime` and `POSTGRES_APP_PASSWORD`.

## Local services
- PostgreSQL 18.7 (Compose): `localhost:55432` (separate `postgres18_data` volume; an older PostgreSQL 17 volume is left untouched)
- Redis: `localhost:6379`
- MQTT: `localhost:1883`

When using the already-installed host PostgreSQL 18 instead of Compose, do not start the Compose `postgres` service; set `POSTGRES_HOST=127.0.0.1` and `POSTGRES_PORT=5432` in `.env`, and initialize the local SUPA database/runtime role there. Do not point the API at both PostgreSQL instances interchangeably.

The Compose MQTT listener permits anonymous connections for local development only. Do not expose it to an untrusted network. Production must use TLS, authentication, and per-device topic ACLs.

The PostgreSQL init script runs only when the data directory is initialized for the first time. If a persistent volume predates the runtime-role setup, create the role and grants manually; do not delete a volume containing data you need.

## API documentation
- OpenAPI schema: `http://localhost:8000/api/schema/`
- Swagger UI: `http://localhost:8000/api/docs/`

## Stop services
Run `docker compose down`. Add `-v` only when intentionally deleting local database and broker data.
