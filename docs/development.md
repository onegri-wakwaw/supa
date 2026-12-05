# Local Development

## Prerequisites
- Git
- Python 3.12–3.14
- Docker Engine with the Compose plugin
- Android Studio only when working on the Android client

## Bootstrap
1. Copy `.env.example` to `.env`.
2. Start local dependencies with `docker compose up -d`.
3. Create a virtual environment and install backend tooling:

   ```bash
   python -m venv .venv
   . .venv/bin/activate
   python -m pip install -e ".[dev]"
   ```

4. Run the current checks:

   ```bash
   ruff check backend
   ruff format --check backend
   python -m compileall -q backend
   ```

## Local services
- PostgreSQL: `localhost:5432`
- Redis: `localhost:6379`
- MQTT: `localhost:1883`

The Compose MQTT listener permits anonymous connections for local development only. Do not expose it to an untrusted network. Production must use TLS, authentication, and per-device topic ACLs.

## Stop services
Run `docker compose down`. Add `-v` only when intentionally deleting local database and broker data.
