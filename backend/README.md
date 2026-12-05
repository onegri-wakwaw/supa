# Backend

Django modular-monolith application lives here.

Planned boundaries:
- platform_core/: identity, tenants, memberships, IAM, module registry, audit, events, API infrastructure.
- modules/<module_key>/: independently bounded business modules.
- config/: settings, URL routing, ASGI/WSGI entrypoints.
- tests/: architecture, tenancy/RLS, API, integration, and module contract tests.

Rules:
1. A module must not import another module's private models.
2. Cross-module work goes through public application services or versioned events.
3. Every tenant-owned record declares tenant ownership and isolation behavior.
4. Migrations are platform-deployed; tenant entitlements do not execute migrations.
5. Background tasks carry and validate explicit tenant context.
