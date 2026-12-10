#!/usr/bin/env bash
# Create a local Django superuser using the restricted database runtime role.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
if [[ -f "$ROOT/.env" ]]; then set -a; source "$ROOT/.env"; set +a; fi
fail() { echo "ERROR: $*" >&2; exit 1; }
command -v python >/dev/null 2>&1 || fail "activate the project's Python virtual environment first"
: "${POSTGRES_DB:=supa}"
: "${POSTGRES_HOST:=127.0.0.1}"
: "${POSTGRES_PORT:=5432}"
: "${POSTGRES_APP_USER:=supa_runtime}"
POSTGRES_APP_PASSWORD="${POSTGRES_APP_PASSWORD:-${SUPA_RUNTIME_DB_PASSWORD:-}}"
[[ -n "$POSTGRES_APP_PASSWORD" && "$POSTGRES_APP_PASSWORD" != "local-runtime-only" ]] || fail "set a non-placeholder POSTGRES_APP_PASSWORD/SUPA_RUNTIME_DB_PASSWORD in .env"
export DJANGO_DB_ENGINE=django.db.backends.postgresql POSTGRES_DB POSTGRES_HOST POSTGRES_PORT POSTGRES_APP_USER POSTGRES_APP_PASSWORD
[[ -f "$ROOT/backend/manage.py" ]] || fail "backend/manage.py not found under repository root: $ROOT"
cd "$ROOT/backend"
exec python manage.py createsuperuser
