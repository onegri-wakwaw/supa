#!/usr/bin/env python
import os
import sys

# `migrate` arguments that inspect migration state without touching the schema.
_READ_ONLY_MIGRATE_FLAGS = frozenset({"--check", "--help", "-h", "--plan", "--version"})
# Options that change the connection or settings before Django parses them itself.
_CONNECTION_OVERRIDES = ("--database", "--settings")


def _configure_runserver_staticfiles(argv):
    """Serve collected and source static assets when using Django's local dev server."""
    if (
        len(argv) > 1
        and argv[1] == "runserver"
        and "--insecure" not in argv
        and "--nostatic" not in argv
    ):
        # runserver is development-only; this enables its staticfiles handler without
        # changing DEBUG or weakening the production WSGI/ASGI configuration.
        argv.append("--insecure")
    return argv


def _applies_schema_changes(argv):
    """Return True when argv runs `migrate` in a mode that writes to the database."""
    if len(argv) < 2 or argv[1] != "migrate":
        return False
    return not any(flag in argv[2:] for flag in _READ_ONLY_MIGRATE_FLAGS)


def _uses_connection_override(argv):
    """Return True when argv selects another database or settings module."""
    for argument in argv[2:]:
        for option in _CONNECTION_OVERRIDES:
            if argument == option or argument.startswith(f"{option}="):
                return True
    return False


def _unprivileged_migration_message(role_name):
    return (
        f"Refusing to apply migrations as PostgreSQL role {role_name!r}: the role "
        'cannot create objects in schema "public", so the migration would fail '
        "with 'permission denied for schema public'.\n"
        "\n"
        "Apply migrations with the trusted owner/migration account and keep the "
        "restricted runtime account for the application server:\n"
        "\n"
        '    POSTGRES_APP_USER="$POSTGRES_USER" POSTGRES_APP_PASSWORD="$POSTGRES_PASSWORD" \\\n'
        "      python backend/manage.py migrate\n"
        "\n"
        "See docs/development.md and docs/architecture/security-baseline.md."
    )


def _guard_migrations(argv):
    """Reject `migrate` early when the connected role cannot change the schema."""
    if not _applies_schema_changes(argv) or _uses_connection_override(argv):
        return

    import django

    django.setup()

    from django.db import connection

    try:
        if connection.vendor != "postgresql":
            return
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT current_user, "
                "has_schema_privilege(current_user, 'public', 'CREATE')"
            )
            role_name, can_create = cursor.fetchone()
    except Exception:
        # Configuration and connectivity problems are reported by `migrate` itself
        # with more context; only a confirmed lack of DDL privileges fails here.
        return

    if not can_create:
        raise SystemExit(_unprivileged_migration_message(role_name))


if __name__ == "__main__":
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    _configure_runserver_staticfiles(sys.argv)
    _guard_migrations(sys.argv)
    from django.core.management import execute_from_command_line
    execute_from_command_line(sys.argv)
