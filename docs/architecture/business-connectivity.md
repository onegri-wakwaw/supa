# Business Connectivity and Role-Specific Portals

## Product intent

SUPA connects independent oyster-mushroom producers with buyers/customers and suppliers while remaining the operational system for each producer tenant. The platform is a multi-sided business network, not a public database of tenant records.

The portal experiences are separate workspaces with different navigation and capabilities. They are not separate identity silos.

## One global identity, multiple business relationships

A human has one global `User` identity. The same person may simultaneously:
- operate or work for one or more producer tenants through `Membership`;
- act as a buyer/customer for several producer tenants;
- act as a supplier for several producer tenants;
- operate their own producer tenant while buying from or supplying another producer.

Portal availability is derived from active memberships and active business relationships. Do not require separate accounts or duplicate email identities for Buyer, Supplier, and Producer.

A portal selection is a user-experience context only. Every API request re-evaluates the relationship, tenant, status, and permission. Hiding a menu or changing the active portal never grants authorization.

## Portal boundaries

### Producer Portal

Producer Portal is the external/business-facing workspace of a producer tenant. Internal production, inventory, finance, HR, and IoT workflows remain owned by their existing business modules and are not rebuilt as portal-specific copies.

Producer capabilities include:
- publish or withdraw harvest/product availability;
- manage offers, price and minimum order quantities;
- review buyer relationships and access grants;
- receive and process buyer orders;
- manage supplier relationships and purchasing requests;
- view delivery, settlement and transaction status;
- expose only approved catalog/offer data to authorized counterparties.

Producer access is backed by the tenant's existing membership and fine-grained tenant permissions. Tenant administrators manage their tenant's business relationships, but cannot install platform code or grant themselves platform-wide module entitlements.

### Buyer Portal

Buyer Portal presents only producers that have explicitly granted the buyer an active relationship and the data allowed by that relationship.

Possible permissions (individually grantable):
- `buyer.catalog.read`
- `buyer.offer.read`
- `buyer.availability.read`
- `buyer.order.create`
- `buyer.order.read_own`
- `buyer.delivery.read_own`
- `buyer.invoice.read_own`
- `buyer.payment.read_own`
- `buyer.availability.notify`

A buyer must never see another buyer's orders, negotiated prices, invoices, payment details, or private notes. Publicly visible offer price is distinct from a buyer-specific negotiated price.

### Supplier Portal

Supplier Portal presents only producer tenants that have established an active supplier relationship with the current global user.

Possible permissions:
- `supplier.catalog.read`
- `supplier.purchase_order.read`
- `supplier.delivery.update`
- `supplier.invoice.submit`
- `supplier.payment_status.read`
- `supplier.quality_document.submit`

Supplier access is limited to purchase orders and records explicitly belonging to that supplier relationship. Supplier access never grants access to production recipes, unrelated inventory, other suppliers, or buyer/customer data.

## Relationship contract

Model the relationship as a tenant-owned grant to a global counterparty identity. The relationship is directional and typed:
- `buyer`: the counterparty buys from the producer tenant;
- `supplier`: the counterparty supplies the producer tenant.

Minimum fields:
- immutable relationship UUID;
- owning tenant;
- global counterparty user;
- relationship type;
- lifecycle status (invited, active, suspended, revoked);
- granted permission codes and optional resource scope;
- created/approved/revoked timestamps and actors;
- audit trail and correlation ID.

Uniqueness is enforced for the owning tenant, counterparty, and relationship type. A buyer relationship in Tenant A does not imply a relationship in Tenant B. Permissions are deny-by-default and can be revoked immediately.

Do not model all buyers/suppliers as tenant memberships. A commercial counterparty is not automatically an employee or tenant operator.

## Harvest availability and offers

Publishing harvest availability is a producer-controlled business action backed by the authoritative harvest/stock records. The portal must not create a second inventory ledger.

An availability publication/offer should reference:
- tenant and source harvest lot(s);
- product/species/grade and unit of measure;
- quantity offered, quantity reserved, and derived quantity available;
- pickup/delivery location and availability window;
- public price and currency, plus optional buyer-specific terms;
- publication state and version;
- actor, timestamps, and audit/correlation metadata.

The available quantity is never a free-standing manually maintained counter. It is derived from eligible saleable harvest stock less reservations/committed quantities, under a transaction lock. Only quality-approved stock is eligible. The source harvest lot remains traceable.

Prices, taxes, delivery fees, discounts, and commercial terms are snapshotted on accepted order lines. Later catalog price changes do not rewrite historical orders.

### Reservation and overselling protection

Order creation must be idempotent and transactionally reserve stock. Lock the relevant stock/offer rows (or use an equivalent atomic conditional update), verify current availability, then create the reservation and order in one database transaction. Competing buyers cannot reserve more than the available quantity. Reservation expiry/release is an explicit state transition and audited.

## Harvest availability notification flow

1. Producer publishes or changes an availability offer through a producer-authorized workflow.
2. The application service commits the stock/offer change and a versioned outbox event in the same transaction.
3. A notification worker resolves active buyer relationships and `buyer.availability.notify` permission for that producer tenant.
4. Buyer notification preferences, quiet hours, and channel settings are applied.
5. FCM sends a short notification. The payload contains a notification/event identifier and safe navigation reference; it is not an authorization token.
6. The Android app opens the relevant offer screen. It fetches current offer data from the API, which rechecks relationship permissions and current availability.

Suggested event names:
- `harvest.availability.published.v1`
- `harvest.availability.changed.v1`
- `harvest.availability.withdrawn.v1`
- `sales.order.placed.v1`
- `sales.order.reservation_expired.v1`

Deduplicate notification deliveries by event ID, recipient, channel, and template/version. Retry transient provider errors with bounded exponential backoff. Invalid/unregistered FCM tokens are deactivated. Do not broadcast tenant stock data to all global users.

Push delivery is best-effort and never changes stock or order state. The offer API remains the source of truth.

## QR-code contract

QR codes are identifiers and input/navigation aids, not proof of identity or permission.

- Use a versioned SUPA URI/deep-link format or an opaque HTTPS universal link.
- Prefer a random opaque identifier or signed, short-lived reference. Never put PII, access tokens, prices, customer data, or direct mutation instructions in a QR payload.
- The server resolves the reference and checks the authenticated user's tenant membership or buyer/supplier relationship before returning details.
- QR scan must not automatically approve, pay, reserve stock, actuate equipment, or commit an inventory mutation. It may prefill a form; the user reviews and confirms the action online.
- Unknown, expired, malformed, or unauthorized QR values fail closed.
- Store the QR schema version and resource type so future formats can be migrated safely.

Initial QR use cases:
- identify baglog/production lot and source lineage;
- identify harvest lot or saleable stock unit;
- prefill goods receipt, dispatch, or stock movement forms;
- identify supplier/buyer records within the caller's allowed tenant scope;
- open an order or delivery detail page after server-side authorization.

## Camera and media

Camera permission is requested only when the user opens a camera feature. QR scanning uses CameraX and on-device ML Kit barcode detection. Photo capture is a separate permission/use case.

Photos for harvest quality, dispatch, and receiving are uploaded to private object storage using short-lived upload/download authorization. Metadata is tenant-scoped and audited. Do not make media public by default.

## Security invariants

- Global identity does not imply commercial access.
- Every buyer/supplier relationship is tenant-owned and directional.
- Permission is checked on every request, not inferred from portal selection.
- Tenant-owned commercial records carry tenant IDs and are protected by PostgreSQL RLS.
- Counterparty-owned records also enforce owner/relationship scoping in application authorization.
- Buyer A cannot access Buyer B's order, invoice, negotiated price, or delivery evidence.
- Supplier A cannot access Supplier B's purchase orders or invoices.
- Producer staff access is separately governed by tenant membership permissions.
- Notifications and QR payloads never bypass API authorization.
- All relationship, offer, reservation, and order state transitions are auditable.

## Delivery sequence

1. M4: native camera/QR scanner, runtime permission flow, FCM registration/receive path, authenticated device-token lifecycle.
2. M6: outbox-driven notification delivery worker, FCM credentials/rotation, delivery observability, preferences and retry/deactivation.
3. M8: business relationship model/API, portal routing and authorization contracts, catalog and availability publication, buyer/supplier views.
4. M9: reservation, order, delivery and settlement workflows, snapshot pricing, reconciliation and end-to-end tests.

This sequence preserves the existing production workflow as the source of harvest/stock truth. Portal work integrates with that domain; it does not redesign production.


## Portal presentation

The three portals are separate application shells and navigation trees over the same global sign-in:
- Producer workspace: tenant-selected, e.g. `/app/producer/`; requires active tenant membership and producer permissions.
- Buyer workspace: cross-producer overview at `/app/buyer/`; every producer card/detail is filtered by an active buyer relationship.
- Supplier workspace: cross-producer overview at `/app/supplier/`; every producer and purchase-order view is filtered by an active supplier relationship.

These paths are planned route namespaces for M8, not routes claimed as shipped in M4. The web implementation should continue using Django views/templates and the existing CSS design system; browser interactivity may use lightweight progressive enhancement, but the product does not introduce a Node.js frontend build toolchain. Native Android uses Compose screens against the same versioned API and receives portal capabilities from server-authorized context.

A person with multiple capabilities can switch portal context without logging out. Switching context clears stale portal-specific client state and reloads the server-authorized context. It never changes or broadens permissions.
