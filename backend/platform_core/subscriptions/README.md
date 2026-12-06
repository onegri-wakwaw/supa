# Subscriptions domain

Reserved for subscription lifecycle, plans, billing records, invoices, payment-provider adapters, and commercial entitlements when those workflows are specified.

Keep plan/billing state distinct from module installation and tenant module entitlements. The platform operator remains authoritative for module availability and tenant activation. Payment-provider callbacks belong in `backend/integrations` and must be verified before invoking subscription application services.

No billing schema or payment behavior is introduced by the architecture-alignment refactor.
