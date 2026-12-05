# SUPA Product Requirements Specification

**Status:** Initial domain baseline — industry and flexible business model confirmed; detailed workflows require validation  
**Version:** 0.1.0  
**Product domain:** Oyster mushroom cultivation (`budidaya jamur tiram`)  
**Repository:** `onegri-wakwaw/supa`

## 1. Purpose

SUPA is a modular, multi-tenant operational platform for organizations involved in oyster mushroom cultivation. It is intended to help a tenant plan, execute, monitor, and review cultivation and its supporting business operations through a web application and a native Android application.

The product must support more than one farm or cultivation business on the same platform while keeping each tenant's operational, commercial, workforce, and device data isolated.

This document establishes the first product baseline. It is not permission to assume every farm follows an identical cultivation method. Cultivation recipes, stage definitions, quality criteria, accounting policies, and local operating procedures must be configurable or explicitly confirmed.

## 2. Product vision and outcomes

SUPA should help a cultivation business:
- maintain a reliable record of cultivation activities and production batches;
- understand the quantity, status, location, and history of cultivation assets and materials;
- monitor environmental conditions in cultivation rooms (kumbung) and respond to exceptions;
- record harvest output, quality, losses, and post-harvest handling;
- connect operational activity to inventory, purchasing, sales, workforce, and financial records where those modules are enabled;
- operate from desktop/web and Android, including workflows that tolerate intermittent connectivity;
- integrate sensors, controllers, and attendance terminals without coupling the business domain to one hardware vendor.

The product should improve traceability, operational visibility, and decision-making. It must not claim to guarantee biological yield or replace agronomic judgment.

## 3. Confirmed business operating models

The product owner has confirmed that SUPA must flexibly support all of the following operating models:

1. **Baglog manufacturer:** produces baglog and may sell it to other businesses.
2. **Cultivation operator:** purchases ready-to-cultivate baglog and manages cultivation through harvest.
3. **Integrated operator:** manufactures baglog and cultivates mushrooms within the same business.
4. **Hybrid operator:** manufactures some baglog internally and purchases the remainder from suppliers.

These are supported configurations, not mutually exclusive tenant types. A tenant may operate more than one model, change its operating mix over time, or enable only the capabilities it actually uses.

Product and architecture implications:
- Baglog manufacturing and mushroom cultivation must be independently usable capabilities with explicit contracts.
- A tenant must not be forced to install, configure, or use baglog manufacturing to use cultivation.
- A baglog producer must be able to operate without enabling cultivation management.
- Purchased and internally produced baglog should converge on a traceable lot/receipt or production-output contract suitable for downstream cultivation.
- Internal production output and purchased receipts remain distinguishable by provenance.
- Inventory, purchasing, production, cultivation, sales, and costing integrations must be optional and entitlement-aware.
- Tenant configuration must not imply that a capability is active merely because another capability references its output.

The owner has confirmed a four-phase internal baglog production workflow, with each phase recording only its own applicable material consumption:

1. **Mixing**
   - A production run may contain multiple separately identifiable mixing batches.
   - Each batch records the raw materials used in the Mixing phase.
   - Tenants can define versioned recipe/preset templates for Mixing. Selecting a preset pre-fills the planned ingredient quantities; the operator can review and record actual consumption. A preset is a convenience and planning input, not proof that stock was consumed.
2. **Logging (compaction)**
   - Logging follows Mixing and has its own phase-specific material usage and optional recipe/preset templates, separate from Mixing.
   - Record the actual number of baglogs produced at this phase (**Real Baglog Quantity**), with rejects or other quantity adjustments traceable where applicable.
3. **Sterilization**
   - Sterilize baglogs produced by Logging, preserving the source batch/lot relationship.
   - For this phase, fuel is the only material-consumption category recorded by the production workflow. Record fuel type and actual quantity; other machine/process observations are operational data, not material consumption.
4. **Inoculation and incubation**
   - **Inoculation:** process sterilized baglogs and record spawn/seed input. Depending on the spawn used, one inoculation batch may produce one variety or be split into two varieties. Preserve the quantity allocated to each variety and its source lineage.
   - **Incubation:** receive the inoculated baglog lots, record their incubation start and progress, and apply the tenant-configured target duration. Completion of incubation does not automatically make baglog available for cultivation or sale.
   - **Post-incubation sorting and inspection:** after incubation, operators physically sort and count the baglogs, recording the inspected total and quantities classified as good/pass and bad/fail. The quantities must reconcile; any discrepancy or adjustment must be traceable. Tenants may record defect/rejection reasons using configurable categories.
   - **Disposition:** only good/pass quantities confirmed by sorting become eligible stock for allocation/transfer to a kumbung or sale to a customer. Bad/fail quantities remain separately recorded as rejected/non-usable output and must not enter ready-to-use or saleable stock. Actual stock movements are posted only when the relevant Inventory capability is enabled and the disposition is confirmed.

The four phases are the high-level production grouping. Inoculation, incubation, and post-incubation sorting/inspection remain distinct recorded stages/activities within phase four. Production runs, phase batches, material usage, quantity transformations, variety splits, incubation lots, inspection results, and subsequent dispositions must retain traceable parent-child relationships. Recipe and incubation configuration versions must be preserved so later edits do not rewrite historical execution. Detailed machine parameters, configurable quality criteria/rejection reasons, costing formulas, and rules for failed/reworked output remain open for validation.

## 4. Target organizations and operating scale

Initial target: oyster mushroom cultivation businesses, including small and medium operators. The architecture must not impose a small-farm ceiling: a tenant may eventually operate multiple sites, warehouses, production areas, and many kumbung.

The tenant is the data and authorization boundary. A tenant may have a hierarchy such as:
- organization;
- site/farm/location;
- operational unit or production area;
- kumbung / cultivation room;
- equipment and devices.

This hierarchy is a proposed model. The final naming and mandatory levels should be validated with real operating practices. A tenant with one site must not be forced to create artificial organizational layers.

## 5. Users and actors

The following are product actor categories, not a final permission matrix:

| Actor | Main responsibility |
|---|---|
| Platform operator | Tenant lifecycle, platform operations, trusted module installation and tenant entitlements |
| Tenant owner / tenant administrator | Tenant configuration, people, permissions, and business oversight |
| Cultivation supervisor | Plans and reviews cultivation work, batches, room conditions, and harvest |
| Cultivation worker | Records assigned operational activities and observations |
| Inventory / warehouse operator | Receives, stores, issues, transfers, and counts materials and products |
| Purchasing operator | Manages supplier-side procurement workflows |
| Sales operator | Manages customer orders, fulfillment, and sales records |
| Finance operator | Records and reviews permitted financial transactions |
| HR / attendance operator | Manages employee records and reconciles attendance |
| Customer / buyer | Uses explicitly granted tenant-scoped access, if a customer portal is enabled |
| Supplier | Uses explicitly granted tenant-scoped access, if a supplier portal is enabled |
| IoT device / attendance terminal | Machine principal that submits only its authorized data or commands |

A person may hold more than one role. Authorization must be permission-based and tenant-scoped, not inferred from a menu or job title.

## 6. Product principles

1. **Tenant isolation by default.** No tenant may read or mutate another tenant's data without a specifically designed and audited platform-level workflow.
2. **Configurable cultivation practice.** Recipes, measurements, stage rules, and quality thresholds may differ by tenant.
3. **Traceability.** Operational records should link to the relevant batch, location, actor, time, and source device where applicable.
4. **Historical integrity.** Confirmed transactions preserve price, unit, description, currency, and applicable commercial terms as snapshots.
5. **Independent modules.** Business capabilities have explicit ownership and contracts; enabling one does not silently activate unrelated capabilities.
6. **Mobile-capable operations.** Core field workflows should be usable on Android; offline behavior is explicit per workflow.
7. **Safe automation.** IoT automation has local failsafes and server-side authorization, expiry, audit, and acknowledgement.
8. **Auditable corrections.** Important records are corrected through traceable adjustments or revisions rather than destructive edits.
9. **Progressive complexity.** A single-site tenant can start simply; multi-site structures remain available without forcing them on every tenant.

## 7. Product capability map

The following is the initial candidate module map. The platform core is not a tenant business module.

### Platform core
- identity and authentication;
- tenant and membership management;
- permissions and audit;
- module catalog, trusted installation metadata, and tenant entitlements;
- API, event, notification, and integration infrastructure;
- device identity and registry primitives.

### Candidate tenant modules
- **Cultivation / production:** cultivation planning, batch tracking, work records, stage transitions, harvest and loss records.
- **Kumbung / environment:** room registry, environmental observations, sensor association, alerts, and authorized automation.
- **Inventory / warehouse:** material and product catalog, stock ledger, locations, receipts, issues, transfers, counts, and adjustments.
- **Purchasing:** supplier relationships, requests, purchase orders, receipts, and supplier documents.
- **Sales:** customer relationships, quotations/orders, fulfillment, delivery, and sales documents.
- **Finance:** cash/bank records, receivables/payables, expense records, and reports; formal accounting scope remains open.
- **People / HR:** employee profiles, schedules, attendance reconciliation, leave, and payroll if approved.
- **IoT operations:** device lifecycle, telemetry, alerts, commands, and firmware/configuration operations.
- **Reporting:** tenant-authorized cross-module operational and commercial reporting.

Modules may be split, combined, renamed, or deferred after workflow validation. A module name does not establish its detailed scope.

## 8. Initial end-to-end business journeys

These journeys describe the likely business lifecycle at a high level. They are not a mandatory universal process sequence.

### 7.1 Configure a cultivation operation
A tenant administrator establishes sites or operating locations, kumbung, relevant equipment, units of measure, material catalog, cultivation parameters, and user permissions. Sensor and device association is optional.

### 7.2 Prepare and start a cultivation batch
An authorized operator records a new cultivation batch, its planned or actual inputs, origin/source, responsible people, location, and relevant parameters. The system assigns a stable identifier and preserves a history of subsequent events.

### 7.3 Record cultivation progress
Workers or supervisors record activities, observations, stage transitions, exceptions, and relevant environmental conditions. The system records who or what submitted each observation and when it occurred.

### 7.4 Monitor kumbung conditions
Sensors submit timestamped readings and device health. The platform evaluates configured thresholds and presents alerts to authorized users. Any actuator command is separately authorized, expires, is acknowledged, and is reconciled against reported device state. Local safety controls remain active even when the network is unavailable.

### 7.5 Record harvest and post-harvest output
An operator records harvest time, source batch and kumbung, quantity, measurement unit, quality/grade if used, rejected or lost quantity, and subsequent disposition. The system must preserve the relationship between output and its source batch.

### 7.6 Manage materials and stock
Material receipts, issues, consumption, transfers, counts, and adjustments are recorded through an auditable stock ledger. Production consumption may be linked to a batch when the workflow is confirmed. The application must not silently invent stock movements from an unconfirmed plan.

### 7.7 Sell and fulfill products
Sales users record customer orders, agreed quantities, prices, units, discounts, taxes, and fulfillment. Confirmed document lines preserve commercial snapshots even if master prices or product descriptions later change.

### 7.8 Reconcile workforce and attendance
Attendance events arrive from supported terminals or authorized manual entry. Raw device events are preserved; normalized attendance records are reconciled against employee identity and tenant schedules. Device PINs or enrollment IDs are not global employee identities.

## 9. Functional requirements

Priority labels: **P0** = required foundation or first usable vertical slice; **P1** = important next capability; **P2** = later/conditional capability. Priorities are planning guidance, not a commitment to ship all candidate modules in the first release.

### 8.1 Tenant and access
- P0: A user can belong to multiple tenants through explicit memberships.
- P0: Every tenant request resolves an authorized tenant context server-side.
- P0: Tenant-owned records are protected by application authorization and PostgreSQL RLS.
- P0: Platform-level module installation is separate from tenant entitlement.
- P1: Tenant administrators can manage tenant-scoped users, roles, and permissions within platform policy.

### 8.2 Cultivation records
- P0: The system can register a cultivation location / kumbung and associate it with a tenant.
- P0: The system can create and identify a cultivation batch or equivalent traceable production unit.
- P0: The system can record timestamped activities and observations against a batch or location.
- P0: Important status changes record actor, timestamp, previous state, and new state.
- P1: Configurable cultivation stages, recipes/parameters, and validation rules.
- P1: Internal baglog production supports multiple Mixing batches in one production run, each with phase-specific material consumption and versioned recipe/preset templates that prefill planned ingredient quantities.
- P1: Logging has its own phase-specific material consumption and records Real Baglog Quantity; it must not reuse Mixing material recipes or consumption records.
- P1: Sterilization consumes only fuel as a production material category and processes traceable Logging output.
- P1: Inoculation records spawn input and supports one or two variety outputs, with quantities and source lineage preserved.
- P1: Incubation receives inoculated lots and uses tenant-configured incubation duration; incubation completion alone does not release stock for use or sale.
- P1: After incubation, operators sort and count baglogs, recording inspected total, good/pass quantity, bad/fail quantity, and traceable discrepancies/adjustments.
- P1: Only confirmed good/pass quantities become eligible for transfer/allocation to a kumbung or sale; bad/fail quantities remain excluded from usable and saleable stock.
- P1: Tenant-configurable defect/rejection reason categories are supported; actual inventory movements require confirmed disposition and the Inventory capability.
- P1: Harvest, quality, rejection, and loss records linked to their source batch.
- P1: Batch history and traceability views.

### 8.3 Kumbung and environmental monitoring
- P0: A tenant can register kumbung and associate authorized devices.
- P0: Telemetry includes device identity, tenant binding, metric, value, unit, event timestamp, ingestion timestamp, and schema version.
- P1: Configurable thresholds, alert routing, acknowledgement, and alert history.
- P1: Historical charts and per-kumbung status.
- P2: Automated control policies, subject to device-specific safety review and explicit tenant authorization.

### 8.4 Inventory and procurement
- P1: Tenant-owned material/product catalog with explicit units of measure.
- P1: Stock movements are append-only ledger events or otherwise fully auditable.
- P1: Receiving, issuing, transfer, count, and adjustment workflows.
- P1: Procurement records link supplier, items, quantities, prices, and receiving evidence.
- P2: Batch-level material costing and valuation policies after accounting rules are defined.

### 8.5 Sales and finance
- P1: Sales documents support tenant-scoped customer relationships and fulfillment status.
- P1: Confirmed document lines snapshot item description, quantity, unit, unit price, currency, discounts, taxes, and relevant terms.
- P1: Receivable/payable and cash/bank records where enabled.
- P2: General ledger, tax treatment, financial statements, and statutory reporting only after jurisdiction and accounting requirements are specified.

### 8.6 People and attendance
- P1: Tenant-scoped employee records and explicit mapping to attendance device enrollment identifiers.
- P1: Raw attendance events and normalized attendance records are stored separately.
- P1: Duplicate, delayed, out-of-order, and unmatched events can be reconciled.
- P2: Payroll, leave, shift rules, and labor-cost allocation after policy requirements are confirmed.

### 8.7 Android and offline operation
- P0: Android users can authenticate and select only tenants they belong to.
- P0: Android navigation reflects enabled modules but server-side authorization remains authoritative.
- P1: Agreed field workflows support durable local drafts and retry-safe synchronization.
- P1: Conflicts are surfaced and resolved according to resource-specific rules; no blanket last-write-wins assumption.
- P2: Broader offline operation and background sync based on field testing.

### 8.8 Audit and reporting
- P0: Security-sensitive and business-critical actions are auditable.
- P1: Batch, kumbung, stock, harvest, attendance, and transaction history views as their modules become available.
- P1: Reports enforce the same tenant and permission boundaries as source records.

## 10. Non-functional requirements

- **Security:** tenant isolation, least privilege, secure device identity, TLS, secret rotation, audit, and protected administrative actions.
- **Reliability:** duplicate-safe integration handling, retry policies, durable background work, and recoverable failures.
- **Performance:** define measurable targets after expected tenant, user, device, and telemetry volumes are collected.
- **Scalability:** support multiple sites and many kumbung per tenant without requiring microservices at the outset.
- **Usability:** responsive web and native Android; field forms should minimize unnecessary typing and expose clear validation.
- **Accessibility:** readable contrast, scalable text, keyboard navigation on web, and accessible Android semantics.
- **Maintainability:** module contracts, migrations, tests, API schemas, and decision records are versioned.
- **Observability:** logs, metrics, traces, integration health, and actionable alerts without leaking tenant secrets.
- **Data integrity:** explicit units, timestamps, provenance, immutable history where required, and transaction snapshots.

Quantitative SLOs, retention periods, backup objectives, and capacity limits remain to be agreed.

## 11. Data and domain rules

1. Every tenant-owned record has an explicit tenant owner, directly or through a rigorously enforced parent relationship.
2. Cross-tenant sharing is never implied by a shared global user, customer, supplier, or device vendor.
3. A cultivation batch has a stable identifier and traceable history.
4. Measurements carry a value, unit, observation time, source, and quality/provenance metadata where applicable.
5. Store both event time and ingestion time for device-originated data.
6. Stock changes are represented by traceable movements; historical movement records are not silently overwritten.
7. Confirmed commercial documents preserve the values needed to reconstruct the agreement at confirmation time.
8. Corrections to critical operational records retain who changed what, when, and why.
9. Recipe, stage, and threshold changes must not retroactively rewrite historical records.
10. Avoid storing biometric templates unless a separately approved, necessary, and legally reviewed use case exists.

## 12. Out of scope until explicitly approved

- A universal agronomic prescription or guaranteed-yield model.
- A fixed cultivation-stage sequence shared by all tenants.
- Automatic actuation without local failsafe and authorization design.
- Full statutory accounting, tax, and payroll compliance.
- Direct support for every fingerprint terminal vendor or proprietary SDK.
- Public customer/supplier portals without a confirmed access and consent model.
- AI disease diagnosis, yield prediction, or autonomous cultivation decisions.
- Marketplace, logistics network, or payment gateway integrations.

## 13. Acceptance criteria for the first product foundation

The foundation is acceptable when:
- a tenant can be represented independently of another tenant;
- a user can have multiple tenant memberships without cross-tenant leakage;
- a basic kumbung and cultivation batch can be represented with tenant ownership;
- batch activities and state transitions are attributable and traceable;
- device telemetry can be authenticated, tenant-scoped, deduplicated, and stored with provenance;
- module entitlement is enforced server-side;
- web/API contracts are documented and Android can consume them;
- tenant isolation is tested at service, API, and database RLS layers;
- unresolved cultivation policies are listed rather than hard-coded as universal rules.

## 14. Open product decisions

The owner and domain stakeholders must validate:
1. Is SUPA for a single farm operator, a SaaS serving many independent growers, or both? Current architecture assumes SaaS multi-tenant.
2. Which cultivation stages and transitions are actually used, and which are configurable?
3. Which detailed fields, equipment parameters, quality checks, and costing rules are required within the confirmed four-phase baglog workflow (Mixing; Logging/compaction; Sterilization; Inoculation & Incubation)?
4. Which cultivation inputs, recipes, and cost calculations must be recorded?
5. How are kumbung, racks, shelves, and baglog positions represented?
6. Which environmental metrics are required (for example temperature, relative humidity, CO₂, or others), and what sensor accuracy/calibration is expected?
7. What constitutes harvest grade, rejection, and post-harvest loss?
8. Are products sold fresh only, or also processed?
9. Which stock costing and financial/accounting methods are required?
10. Which attendance terminal vendors/models and protocols must be supported first?
11. Which users need offline operation, and for which exact workflows?
12. What are expected tenant, site, kumbung, device, user, and telemetry volumes?

## 15. Change control

When an answer to an open decision is confirmed:
- update this specification and the relevant domain/architecture document;
- add an ADR when it changes an architectural constraint or accepted product decision;
- add acceptance criteria and tests;
- identify migration and backward-compatibility impact;
- do not silently turn a provisional workflow into a mandatory platform rule.
