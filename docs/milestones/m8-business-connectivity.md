# M8 — Business Connectivity and Role-Specific Portals

## Outcome

A global SUPA identity can enter separate Producer, Buyer, and Supplier portal experiences according to current tenant memberships and commercial relationships. Producers can publish harvest availability from authoritative stock; authorized buyers can discover it without seeing unrelated tenant or buyer data.

## Domain boundaries

- One global human identity; no duplicate accounts for buyer/supplier/producer personas.
- Producer staff access uses tenant Membership plus fine-grained tenant permissions.
- Buyer and supplier access use separate directional tenant-owned business relationships.
- Commercial counterparties are not automatically tenant employees.
- Existing production and inventory modules remain the source of truth. Portal features call their public application services and do not create duplicate stock records.
- Baglog manufacture and mushroom cultivation remain independently usable capabilities; integrated and hybrid tenants remain supported.

## Relationship lifecycle

Relationship types:
- Buyer: the global counterparty buys products from the owning producer tenant.
- Supplier: the global counterparty supplies goods/services to the owning tenant.

Lifecycle: invited → active → suspended/revoked. All transitions record actor, timestamp, reason code, and audit correlation. Grants are deny-by-default and can be revoked independently for each tenant.

Buyer and supplier permission examples are defined in `docs/architecture/business-connectivity.md`. A relationship grant must never be treated as a platform role or tenant membership.

## Portal experiences

- Producer Portal: publish/withdraw offers, manage relationships, review orders, coordinate supplier purchasing and view fulfilment status.
- Buyer Portal: see only producers that granted an active buyer relationship, view authorized catalog/availability, place orders when granted, and access only the buyer's own transactions.
- Supplier Portal: see only producer tenants that granted an active supplier relationship, access only the purchase orders, deliveries, invoices, and payment status explicitly granted.

Portal selection is navigation context, not authorization. API permission checks are mandatory on every request.

## Harvest offer contract

An offer references approved harvest lot(s), product/grade/unit, offered/reserved/available quantities, location, availability window, price/currency, and publication version. Available quantity derives from eligible saleable stock minus reservations. No free-standing manually edited availability counter is allowed.

Availability publication/change/withdrawal emits an outbox event in the same transaction. M6 notification delivery resolves active buyers with the specific availability-notification permission and preference.

## Exit criteria

- A single identity can act in multiple portal contexts without account duplication.
- Cross-tenant buyer and supplier relationship isolation tests pass.
- Buyer A cannot read Buyer B's order/price/invoice; Supplier A cannot read Supplier B's purchase order/invoice.
- Revoking a relationship blocks the next API request.
- Producer offer availability reconciles with approved harvest stock and reservations.
- Offers are not visible to unlinked or unauthorized counterparties.
- Portal navigation and API permission contracts are documented and tested.

## Not in M8

Atomic order reservation, fulfilment, delivery evidence, and settlement are M9. The production lifecycle itself is not redesigned in this milestone.
