#!/usr/bin/env bash
set -euo pipefail

: "${SUPA_RUNTIME_DB_PASSWORD:=local-runtime-only}"

psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  --set=runtime_password="$SUPA_RUNTIME_DB_PASSWORD" \
  --set=db_name="$POSTGRES_DB" \
  --set=owner_name="$POSTGRES_USER" <<'SQL'
SELECT format(
    'CREATE ROLE supa_runtime LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS',
    :'runtime_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'supa_runtime')
\gexec

GRANT CONNECT ON DATABASE :"db_name" TO supa_runtime;
GRANT USAGE ON SCHEMA public TO supa_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE :"owner_name" IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO supa_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE :"owner_name" IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO supa_runtime;
SQL
