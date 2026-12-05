# Domain Boundaries and Initial Capability Map

## Confirmed product domain

The owner has confirmed that SUPA is intended for **oyster mushroom cultivation (budidaya jamur tiram)**. The product requirements baseline is documented in [Product Requirements Specification](../product-requirements.md), with a more detailed provisional vocabulary and cultivation lifecycle in [Oyster Mushroom Cultivation Domain](../domain/oyster-mushroom-cultivation.md).

This confirms the industry, not every operational rule. Cultivation stages, recipes, baglog sourcing/production model, environmental metrics, grading, costing, and sales channels still require validation. Do not treat typical cultivation practices as universal tenant requirements.

## Platform core (not a tenant business module)

- Identity and authentication integration.
- Tenant registry and lifecycle.
- Membership and authorization.
- Module catalog, installation metadata, and tenant entitlements.
- Audit, notifications, API infrastructure.
- Event/outbox/inbox infrastructure.
- Device registry and integration security primitives where shared.

## Initial oyster mushroom cultivation capability map

- **Cultivation:** traceable batches, configurable stages, activities, observations, harvest, quality, and loss records.
- **Kumbung / environment:** cultivation-room registry, room assignments, environmental readings, alerts, and safe automation workflows.
- **Baglog production (conditional):** internal manufacturing records for tenants that produce their own baglog; purchased baglog must also be supported unless the product owner narrows scope.
- **Inventory / warehouse:** materials, baglog and harvested/processed product stock, locations, movements, counts, and adjustments.
- **Purchasing:** supplier relationships, requests/orders, receipts, and supplier documents.
- **Sales:** customer relationships, quotations/orders, fulfillment, delivery, and sales documents.
- **Finance:** cash/bank records, receivables/payables, costing, and reporting; accounting policy requires explicit definition.
- **People / attendance:** employee records, schedules, attendance reconciliation, leave, and payroll only when approved.
- **IoT operations:** device lifecycle, telemetry, alerts, commands, and firmware/configuration operations.
- **Reporting:** tenant-authorized operational and financial views.

These are capability boundaries, not a final module installation list. A capability can be split, combined, renamed, or deferred after workflow validation. Module boundaries should follow cohesive business ownership and change patterns, not merely menu categories.

## Shared concepts

A shared concept is not automatically a shared database model. Define ownership first. For example, a product/catalog may be owned by inventory or a dedicated catalog module; sales may consume its public contract rather than write its private tables.

## Commercial data integrity

When a transaction is confirmed, snapshot the price, unit, currency, tax/discount terms, and relevant description needed to interpret the historical document. A later master-data edit must not rewrite prior transaction meaning. Exact fields depend on the confirmed domain.

## Customer and supplier relationships

If global external identities are required, keep global identity separate from tenant-specific relationship, credit terms, price agreements, permissions, and transaction history. A party's relationship with one tenant must not grant access to another tenant's data.

## Boundary review questions

Before adding a module, answer:
1. What business capability does it own?
2. What data is authoritative inside it?
3. Which public services and events does it expose?
4. Which other modules depend on it, and why?
5. What tenant permissions protect it?
6. What happens when it is disabled?
7. Which web/mobile clients support it?
8. How are its data and integrations tested?
