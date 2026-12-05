# Domain Boundaries and Initial Capability Map

## Important qualification

SUPA's exact business vertical and detailed workflows have not yet been confirmed. This document defines platform-level boundaries and a provisional capability map, not a frozen product backlog. Do not create detailed business entities or workflows from these names alone.

## Platform core (not a tenant business module)

- Identity and authentication integration.
- Tenant registry and lifecycle.
- Membership and authorization.
- Module catalog, installation metadata, and tenant entitlements.
- Audit, notifications, API infrastructure.
- Event/outbox/inbox infrastructure.
- Device registry and integration security primitives where shared.

## Candidate business capability areas

These are candidates to validate with the owner:
- **Operations/production:** operational plans, work orders, execution, quality, and traceability.
- **Inventory:** item catalog, stock ledger, locations, adjustments, and reservations.
- **Purchasing:** suppliers, purchase requests/orders, receipts, and supplier invoices.
- **Sales:** customers, quotations/orders, fulfillment, and sales documents.
- **Finance:** cash/bank transactions, receivables/payables, journals, and reporting; accounting policy requires explicit definition.
- **People/HR:** employee records, schedules, attendance, leave, and payroll; privacy and jurisdiction-specific rules require review.
- **CRM:** customer/supplier relationship records and communication history.
- **Warehouse:** storage locations, transfers, picking, packing, and stock counts.
- **Reporting:** tenant-authorized operational and financial views.
- **IoT management:** device registry views, telemetry dashboards, alerts, and authorized command workflows.

A candidate can later be split, combined, renamed, or omitted. Module boundaries should follow cohesive business ownership and change patterns, not merely menu categories.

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
