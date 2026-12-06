# M9 — Commercial Transactions and Fulfilment

## Outcome

Buyers can place traceable orders against producer offers; producers can reserve available harvest stock safely; suppliers can fulfil purchase orders; all commercial values and state transitions remain auditable.

## Scope

- Buyer cart/quote/order creation under an active buyer relationship and explicit `buyer.order.create` permission.
- Atomic stock reservation against approved harvest lots and current offer availability.
- Idempotent create/cancel/confirm operations and explicit reservation expiry/release.
- Immutable snapshots for unit price, currency, tax, discounts, delivery fees, negotiated terms, and product description on order lines.
- Producer order processing and fulfilment state machine.
- Supplier purchase orders, dispatch notices, goods receipt, invoice submission, and payment status.
- Delivery scheduling, proof of delivery, and private tenant-scoped photo/document evidence.
- Returns, quantity discrepancy handling, credit/refund/settlement reconciliation where approved.
- QR references for order, package, dispatch, receiving, and stock-unit identification.

## Stock reservation invariants

- Only quality-approved, saleable harvest stock can be offered.
- Offered quantity cannot exceed eligible unreserved stock.
- Reservation creation locks the authoritative offer/stock rows or uses an equivalent atomic conditional update.
- Competing orders cannot reserve more than available stock.
- A retry with the same idempotency key returns the original result and cannot reserve twice.
- Cancellation, expiry, and release are explicit audited transitions.
- The offer availability projection is updated from authoritative stock/reservation events, not edited as an independent inventory ledger.

## Commercial snapshot invariants

At order acceptance, persist the exact product/grade description, quantity/unit, unit price/currency, discount/tax, delivery charge, and agreed commercial terms. Catalog or negotiated-price changes do not rewrite an existing order.

## Exit criteria

- Concurrent reservation tests prove no overselling.
- Idempotent retries do not duplicate orders or reservations.
- Price and terms snapshots remain stable after catalog changes.
- Buyer/supplier cross-account and cross-tenant access tests pass.
- Delivery/receiving evidence remains private and tenant-scoped.
- Every order, reservation, fulfilment, invoice, and settlement transition is auditable.
