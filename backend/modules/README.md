# Business modules

This package is the boundary for tenant business capabilities (for example production, inventory, finance, purchasing, sales, HR, and reporting).

Rules:
- Business modules own workflows and business rules; they do not own global identity, tenant membership, platform entitlements, or cross-cutting delivery infrastructure.
- Every tenant-owned query and command must preserve tenant scoping and database RLS.
- Platform module catalog/install/entitlement administration remains in `platform_core.modules`.
- Module-to-module communication should use explicit application services or versioned events, not imports of another module's persistence internals.
- Existing production workflows from the established application are to be integrated/preserved, not redesigned as part of this structural refactor.

A module gets a Django app and migrations when it owns persistent business models. Avoid placeholder apps with empty migrations.
