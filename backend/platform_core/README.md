# Platform Core

Owns global human identity, tenant registry/membership, platform roles, tenant role baseline, module catalog, tenant entitlements, and validated request tenant selection.

Module manifests are trusted platform metadata. Tenant administrators cannot install code, run migrations, or grant entitlements. Tenant enablement is an authorization state change only; it never executes migrations.

PostgreSQL RLS is not implemented in M1 and is a required M2 gate. Do not treat M1's application-level context as database isolation.
