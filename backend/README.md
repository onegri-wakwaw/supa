# Backend

Django modular-monolith application.

## M1 platform core

The executable Django project establishes global email-based human identity, tenant registry and multi-tenant membership, separate platform roles and tenant roles, server-validated tenant selection through `X-Tenant-Slug`, and platform-controlled module catalog installation and tenant entitlements.

## Local setup

From the repository root:

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
python backend/manage.py migrate
python backend/manage.py createsuperuser
python backend/manage.py runserver
```

SQLite is the lightweight default for local platform-core development. Set `DJANGO_DB_ENGINE=django.db.backends.postgresql` and the `POSTGRES_*` variables to use PostgreSQL. PostgreSQL RLS and restricted runtime-role enforcement are M2 gates; M1 tenant context is application-level only.

## API

- `GET /api/v1/me/`
- `GET /api/v1/tenants/`
- `GET /api/v1/tenant/modules/` with an authorized `X-Tenant-Slug` header

Authentication currently uses Django session authentication. OAuth2/OIDC/PKCE is not silently approximated here and remains a later API/mobile authentication decision.
