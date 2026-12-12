#!/usr/bin/env python
import os
import sys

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


if __name__ == "__main__":
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    _configure_runserver_staticfiles(sys.argv)
    from django.core.management import execute_from_command_line
    execute_from_command_line(sys.argv)
