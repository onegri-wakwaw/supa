#!/usr/bin/env bash
# Process one exact A3 issuance intent using the isolated step-ca POC.
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
if [[ -f "$ROOT/.env" ]]; then set -a; source "$ROOT/.env"; set +a; fi
fail() { echo "ERROR: $*" >&2; exit 1; }
[[ $# -eq 2 ]] || fail "usage: $0 <tenant-uuid> <intent-uuid>"
python - "$1" "$2" <<'PY'
import re, sys
for value in sys.argv[1:]:
    if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", value):
        raise SystemExit("tenant and intent IDs must be canonical lowercase UUID v4 values")
PY
: "${POSTGRES_DB:=supa}"
: "${POSTGRES_HOST:=127.0.0.1}"
: "${POSTGRES_PORT:=5432}"
: "${POSTGRES_APP_USER:=supa_runtime}"
: "${A3_LAB_STATE_DIR:=${XDG_STATE_HOME:-$HOME/.local/state}/supa/a3-lab}"
: "${SUPA_STEP_CA_URL:=https://localhost:19443}"
: "${SUPA_STEP_CA_ROOT_CERTIFICATE:=$ROOT/infrastructure/pki/step-ca/poc/state/certs/root_ca.crt}"
: "${SUPA_STEP_CA_PROVISIONER:=admin}"
: "${SUPA_STEP_CA_PROVISIONER_PASSWORD_FILE:=$ROOT/infrastructure/pki/step-ca/poc/state/secrets/provisioner-password}"
: "${SUPA_STEP_CA_JOURNAL:=$A3_LAB_STATE_DIR/step-ca-journal.sqlite3}"
: "${SUPA_STEP_CA_CLI_COMMAND:=step}"
: "${SUPA_STEP_CA_CERTIFICATE_LIFETIME:=23h}"
POSTGRES_APP_PASSWORD="${POSTGRES_APP_PASSWORD:-${SUPA_RUNTIME_DB_PASSWORD:-}}"
[[ -n "$POSTGRES_APP_PASSWORD" && "$POSTGRES_APP_PASSWORD" != "local-runtime-only" ]] || fail "set a non-placeholder POSTGRES_APP_PASSWORD/SUPA_RUNTIME_DB_PASSWORD in .env"
[[ -s "$SUPA_STEP_CA_ROOT_CERTIFICATE" && -s "$SUPA_STEP_CA_PROVISIONER_PASSWORD_FILE" ]] || fail "step-ca POC is not initialized"
command -v "$SUPA_STEP_CA_CLI_COMMAND" >/dev/null 2>&1 || fail "step CLI 0.30.2 is required on PATH"
step_version="$("$SUPA_STEP_CA_CLI_COMMAND" version 2>/dev/null)" || fail "could not read step CLI version"
[[ "$step_version" == *"0.30.2"* ]] || fail "step CLI must be pinned to version 0.30.2"
export DJANGO_DB_ENGINE=django.db.backends.postgresql POSTGRES_DB POSTGRES_HOST POSTGRES_PORT POSTGRES_APP_USER POSTGRES_APP_PASSWORD
export SUPA_STEP_CA_URL SUPA_STEP_CA_ROOT_CERTIFICATE SUPA_STEP_CA_PROVISIONER SUPA_STEP_CA_PROVISIONER_PASSWORD_FILE SUPA_STEP_CA_JOURNAL SUPA_STEP_CA_CLI_COMMAND SUPA_STEP_CA_CERTIFICATE_LIFETIME
echo "Checking restricted PostgreSQL worker identity..."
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
        "SELECT r.rolsuper, r.rolbypassrls, r.rolcreatedb, r.rolcreaterole, "
        "current_setting('row_security'), "
        "(SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname='public' AND c.relname = ANY(%s) "
        "AND pg_get_userbyid(c.relowner)=current_user) "
        "FROM pg_roles r WHERE r.rolname=current_user",
        (["platform_core_device", "platform_core_deviceassignment", "platform_core_devicecredential"],),
    )
    row = cursor.fetchone()
if row is None or any(row[index] for index in (0, 1, 2, 3)) or row[4] != "on" or row[5]:
    raise SystemExit("Worker DB role must be non-owner, non-superuser, NOCREATEDB, NOCREATEROLE, NOBYPASSRLS with row_security=on")
PY
cd "$ROOT/backend"
exec python manage.py process_device_issuance --tenant-id "$1" --intent-id "$2"
