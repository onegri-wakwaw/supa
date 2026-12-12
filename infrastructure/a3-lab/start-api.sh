#!/usr/bin/env bash
# Run the A3-only Django API on loopback; Caddy provides the LAN-facing HTTPS.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
if [[ -f "$ROOT/.env" ]]; then
  set -a
  # Local .env is an operator-controlled file; never commit it.
  source "$ROOT/.env"
  set +a
fi
fail() { echo "ERROR: $*" >&2; exit 1; }
for command in python openssl pg_isready; do command -v "$command" >/dev/null 2>&1 || fail "missing command: $command"; done
: "${POSTGRES_DB:=supa}"
: "${POSTGRES_USER:=supa}"
: "${POSTGRES_HOST:=127.0.0.1}"
: "${POSTGRES_PORT:=5432}"
: "${POSTGRES_APP_USER:=supa_runtime}"
: "${DJANGO_ALLOWED_HOSTS:=supa-api.home.arpa,localhost,127.0.0.1}"
: "${A3_API_HOSTNAME:=supa-api.home.arpa}"
case ",$DJANGO_ALLOWED_HOSTS," in
  *,"$A3_API_HOSTNAME",*) ;;
  *) DJANGO_ALLOWED_HOSTS="$A3_API_HOSTNAME,$DJANGO_ALLOWED_HOSTS" ;;
esac
: "${A3_LAB_STATE_DIR:=${XDG_STATE_HOME:-$HOME/.local/state}/supa/a3-lab}"
: "${SUPA_STEP_CA_URL:=https://localhost:19443}"
: "${SUPA_STEP_CA_ROOT_CERTIFICATE:=$ROOT/infrastructure/pki/step-ca/poc/state/certs/root_ca.crt}"
: "${SUPA_STEP_CA_PROVISIONER:=admin}"
: "${SUPA_STEP_CA_PROVISIONER_PASSWORD_FILE:=$ROOT/infrastructure/pki/step-ca/poc/state/secrets/provisioner-password}"
: "${SUPA_STEP_CA_JOURNAL:=$A3_LAB_STATE_DIR/step-ca-journal.sqlite3}"
: "${SUPA_STEP_CA_CLI_COMMAND:=step}"
: "${SUPA_STEP_CA_CERTIFICATE_LIFETIME:=23h}"
[[ "${POSTGRES_PASSWORD:-}" != "local-development-only" && -n "${POSTGRES_PASSWORD:-}" ]] || fail "set a non-placeholder local POSTGRES_PASSWORD in .env"
POSTGRES_APP_PASSWORD="${POSTGRES_APP_PASSWORD:-${SUPA_RUNTIME_DB_PASSWORD:-}}"
[[ -n "$POSTGRES_APP_PASSWORD" && "$POSTGRES_APP_PASSWORD" != "local-runtime-only" ]] || fail "set POSTGRES_APP_PASSWORD/SUPA_RUNTIME_DB_PASSWORD in .env"
[[ -s "$SUPA_STEP_CA_ROOT_CERTIFICATE" && -s "$SUPA_STEP_CA_PROVISIONER_PASSWORD_FILE" ]] || fail "initialize the isolated step-ca POC first; CA root or provisioner password is missing"
command -v "$SUPA_STEP_CA_CLI_COMMAND" >/dev/null 2>&1 || fail "install pinned step CLI 0.30.2 and ensure it is on PATH"
step_version="$("$SUPA_STEP_CA_CLI_COMMAND" version 2>/dev/null)" || fail "could not read step CLI version"
[[ "$step_version" == *"0.30.2"* ]] || fail "step CLI must be pinned to version 0.30.2"
pg_isready -h "$POSTGRES_HOST" -p "$POSTGRES_PORT" -U "$POSTGRES_USER" -d "$POSTGRES_DB" >/dev/null || fail "PostgreSQL is not ready; start the root compose postgres service"
export DJANGO_DB_ENGINE=django.db.backends.postgresql POSTGRES_HOST POSTGRES_PORT POSTGRES_DB POSTGRES_USER
export POSTGRES_APP_USER POSTGRES_APP_PASSWORD DJANGO_DEBUG=false DJANGO_ALLOWED_HOSTS A3_API_HOSTNAME
export DJANGO_TRUST_X_FORWARDED_PROTO=true
export DJANGO_SECRET_KEY="${DJANGO_SECRET_KEY:-$(openssl rand -hex 32)}"
export SUPA_STEP_CA_URL SUPA_STEP_CA_ROOT_CERTIFICATE SUPA_STEP_CA_PROVISIONER SUPA_STEP_CA_PROVISIONER_PASSWORD_FILE SUPA_STEP_CA_JOURNAL SUPA_STEP_CA_CLI_COMMAND SUPA_STEP_CA_CERTIFICATE_LIFETIME
mkdir -p "$(dirname "$SUPA_STEP_CA_JOURNAL")"
chmod 0700 "$(dirname "$SUPA_STEP_CA_JOURNAL")"
cd "$ROOT/backend"
echo "Applying migrations as the local database owner (not the runtime API role)..."
POSTGRES_APP_USER="$POSTGRES_USER" POSTGRES_APP_PASSWORD="$POSTGRES_PASSWORD" python manage.py migrate --noinput
echo "Checking restricted PostgreSQL runtime identity..."
python - <<'PY'
import os
import psycopg
connection = psycopg.connect(
    host=os.environ["POSTGRES_HOST"], port=os.environ["POSTGRES_PORT"],
    dbname=os.environ["POSTGRES_DB"], user=os.environ["POSTGRES_APP_USER"],
    password=os.environ["POSTGRES_APP_PASSWORD"],
)
with connection, connection.cursor() as cursor:
    cursor.execute(
        "SELECT r.rolsuper, r.rolbypassrls, r.rolcreatedb, r.rolcreaterole, current_setting('row_security'), "
        "(SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname='public' AND c.relname = ANY(%s) "
        "AND pg_get_userbyid(c.relowner)=current_user) "
        "FROM pg_roles r WHERE r.rolname=current_user",
        (["platform_core_device", "platform_core_deviceassignment", "platform_core_devicecredential"],),
    )
    row = cursor.fetchone()
if row is None or any(row[index] for index in (0, 1, 2, 3)) or row[4] != "on" or row[5]:
    raise SystemExit("Configured API database identity must be non-owner, non-superuser, NOCREATEDB, NOCREATEROLE, NOBYPASSRLS with row_security=on")
PY
echo "Starting A3-only Django API on 127.0.0.1:8000. Keep this terminal open."
exec python manage.py runserver 127.0.0.1:8000 --noreload
