# Shared infrastructure

This package is reserved for genuinely cross-cutting backend utilities such as database helpers, security primitives, observability, and test support.

Do not place business rules here. Prefer a domain-owned implementation until a second independent domain has a real reuse requirement. Shared utilities must not become a hidden dependency path around domain boundaries.
