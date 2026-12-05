# Oyster Mushroom Cultivation Domain Baseline

**Status:** Industry and flexible operating models confirmed by owner; detailed operational rules remain provisional  
**Related specification:** [Product Requirements Specification](../product-requirements.md)

## 1. Domain scope

SUPA serves businesses involved in cultivating oyster mushrooms (`jamur tiram`). The initial domain model should support traceability from cultivation planning and inputs through cultivation activity, environmental monitoring, harvest, stock handling, and sale.

This document intentionally avoids prescribing a single biological process. Cultivation methods, stage names, recipes, environmental thresholds, and harvest criteria vary by operator and must be validated before they become mandatory workflows.

## 2. Confirmed operating model flexibility

SUPA must support all of these models, including combinations within one tenant:

- **Baglog manufacturer:** manufactures baglog for sale to other growers.
- **Cultivation operator:** purchases ready baglog and manages incubation/cultivation through harvest.
- **Integrated operator:** manufactures baglog and cultivates mushrooms.
- **Hybrid operator:** produces a portion of its baglog internally and purchases the balance.

These are capability configurations rather than exclusive tenant categories. Do not encode a tenant-wide enum that forces exactly one business model. Prefer independently enabled capabilities and explicit source/provenance on baglog lots.

### Domain consequences

- Internal baglog production output and purchased baglog receipts must remain distinguishable.
- Both sources must be representable as traceable baglog lots that can enter the cultivation workflow.
- Cultivation must not depend on the internal baglog manufacturing module.
- Baglog manufacturing must be usable without the cultivation module.
- Hybrid sourcing must allow multiple supply sources for the same tenant and period.
- Inventory movements must reflect actual production output or actual receipt, not a planned quantity.
- Inter-module references must use public contracts/events, not direct writes into another module's tables.

## 3. Suggested domain vocabulary

| Concept | Working meaning | Important boundary |
|---|---|---|
| Tenant | Independent farm/business organization | Root data isolation boundary |
| Site / farm | Physical operating location | Optional hierarchy beneath tenant |
| Kumbung | Cultivation room/building | Tenant-owned location/asset |
| Cultivation batch | Traceable group of cultivation units managed together | Stable identity and lifecycle history |
| Cultivation unit | Individual baglog or other tracked unit, if required | Tracking granularity is an open decision |
| Cultivation stage | Configurable phase in a tenant's process | Do not hard-code one universal sequence |
| Activity / work record | Work performed by a person or process | Attributable and timestamped |
| Material / input | Item consumed or used in cultivation | Inventory ownership and unit definitions |
| Recipe / cultivation profile | Reusable set of inputs or operating parameters | Versioned; historical runs retain applied version |
| Observation | Measurement or human-recorded condition | Includes unit, time, source, provenance |
| Device | Sensor, controller, gateway, or terminal | Machine identity, not a human account |
| Harvest lot | Output harvested from a batch/location at a time | Traceable to source |
| Grade / quality result | Tenant-defined quality classification | Configurable criteria |
| Loss / rejection | Quantity not accepted as saleable output | Reason and disposition recorded |
| Stock movement | Receipt, issue, transfer, count, or adjustment | Auditable ledger |
| Sales document | Commercial agreement/order/invoice/fulfillment record | Confirmed terms are snapshotted |

Names are provisional and may be refined with domain stakeholders.

## 4. Candidate cultivation lifecycle

A typical cultivation business may need to represent some or all of these conceptual phases:

1. **Input sourcing and preparation** — procure or prepare raw materials and cultivation inputs.
2. **Baglog sourcing or production** — acquire ready baglog or manufacture baglog internally.
3. **Incubation / spawn run** — track the relevant batch while mycelium colonizes the substrate.
4. **Transfer / fruiting preparation** — move or prepare eligible units for fruiting conditions, if this is a distinct operation for the tenant.
5. **Fruiting and maintenance** — record room conditions, watering or other work, inspections, and exceptions.
6. **Harvest cycles** — record one or more harvest events from a batch or cultivation unit.
7. **Post-harvest handling** — sorting, grading, weighing, packaging, storage, and dispatch as applicable.
8. **Completion / disposal** — close the batch or record spent substrate and other disposition.

These are conceptual labels, not a prescribed state machine. Tenants may combine phases, rename them, add steps, or omit phases that do not apply. A batch may have repeated harvest cycles. The system should distinguish a batch's lifecycle state from individual work activities and harvest events.

### Key modeling rule

Do not encode the entire cultivation process as one mutable status field. Prefer:
- a configurable stage definition and version;
- explicit batch-stage transition records;
- separate activity/work records;
- separate observations and environmental readings;
- separate harvest and loss records.

This preserves history when process definitions change.

## 5. Baglog production versus purchased baglog

SUPA should be able to support both business models unless the owner narrows the scope:

- **Purchased baglog:** tenant receives baglog from an external supplier and records supplier, quantity, receipt, lot/batch reference, and relevant quality information.
- **Internally produced baglog:** tenant records production inputs, recipe/profile version, production activities, output quantity, rejected quantity, and cost evidence.

The two paths should converge on a traceable cultivation input/lot contract without forcing every tenant to operate a baglog manufacturing facility.

### Confirmed internal baglog production workflow

Internal production is organized into four phases, with the operational stages recorded individually:

1. **Mixing**
   - Record the recipe/profile version used.
   - Record planned and actual quantities for each ingredient, with explicit units.
   - Link actual material consumption to the production batch and inventory movements when the inventory capability is enabled.
2. **Logging (compaction)**
   - Record baglog filling and compaction as the next production stage.
   - Capture quantities processed, accepted output, rejects, and relevant exceptions when those measures are configured.
3. **Sterilization**
   - Record each sterilization run against the production batch, including configured process observations and outcome.
   - Specific machine parameters, validation ranges, and required quality checks remain tenant/domain decisions.
4. **Inoculation and incubation**
   - Record inoculation as a distinct timestamped activity, including the relevant spawn/input lot and quantity where tracked.
   - Track incubation separately after inoculation, while keeping both stages grouped under the fourth high-level phase.
   - Each tenant configures its target incubation duration. Preserve the configuration/version applied to the batch, actual incubation start and completion timestamps, elapsed duration, status, and deviations or exceptions as applicable.
   - Do not hard-code one universal incubation duration or assume that all tenants use the same incubation conditions.

The four phases are a stable high-level grouping confirmed by the product owner. The underlying process definition should remain versioned and extensible for tenant-specific measurements, optional checkpoints, repeated work, rework, and quality controls. The exact data fields, machine parameters, acceptance criteria, overhead allocation, costing, and handling of failed/rejected batches remain open for validation.

## 6. Kumbung and environmental monitoring

A kumbung is a tenant-owned operational location. The model may later include capacity, physical zones/racks, responsible staff, equipment, and attached devices. Avoid assuming a fixed rack or baglog-position hierarchy until required by actual operations.

Environmental observations should be modeled independently of dashboard presentation. A reading should include:
- tenant and device identity;
- metric key and schema version;
- numeric value and unit;
- device-observed timestamp and server-ingested timestamp;
- sensor/channel identifier when relevant;
- quality, calibration, or diagnostic metadata when available.

Temperature and relative humidity are likely initial metrics, but final sensor set, accuracy, calibration interval, sampling frequency, and alert thresholds remain open decisions. CO₂ or other metrics must not be treated as required until confirmed.

For actuator control, the controller must preserve safe local behavior if cloud connectivity is lost. Cloud commands require scope validation, expiry, audit, acknowledgement, and resulting-state confirmation. Do not treat command delivery as proof that an actuator changed state.

## 7. Harvest and product traceability

A harvest event should be independently recorded and linked to its source batch and, where tracked, source cultivation unit and kumbung. Candidate fields:
- harvested-at time;
- quantity and unit;
- grade/quality classification;
- accepted, rejected, or lost quantities;
- responsible person;
- weighing or source evidence;
- destination or disposition.

The product catalog and grade taxonomy should be tenant-configurable. If the business sells fresh and processed products, distinguish raw harvest lots from processed inventory and finished goods rather than overwriting the original harvest record.

## 8. Inventory and costing relationships

Cultivation operations may consume raw materials, packaging, cleaning supplies, and other inventory. Model planned requirements separately from actual stock movements. A plan or recipe must not decrement stock automatically unless a confirmed execution event authorizes the issue.

Actual consumption should be traceable to:
- item and unit of measure;
- quantity;
- source and destination location;
- batch or activity reference where applicable;
- actor and timestamp;
- cost basis where applicable.

Costing policy (for example valuation method, overhead allocation, work-in-progress treatment, and loss accounting) is not defined by this domain map and requires explicit product/accounting decisions.

## 9. Candidate domain module ownership

| Capability | Likely owner | Public contract examples |
|---|---|---|
| Cultivation batches and activities | Cultivation module | Batch, stage transition, activity, observation |
| Kumbung registry and room operations | Kumbung / environment module | Kumbung, room status, assignment |
| Sensor/device lifecycle | IoT operations module / platform device core | Device, telemetry, alert, command |
| Materials and stock | Inventory module | Item, stock movement, location |
| Baglog internal manufacturing | Production module or cultivation sub-capability | Production order, input/output lot |
| Harvest and grading | Cultivation / harvest capability | Harvest lot, grade, loss |
| Purchasing | Purchasing module | Supplier, purchase order, receipt |
| Sales and fulfillment | Sales module | Customer, order, delivery, sales line |
| Employee and attendance | People module plus attendance adapter | Employee mapping, raw event, normalized attendance |
| Operational reporting | Reporting capability | Tenant-authorized read models |

These are ownership proposals. Avoid shared-table writes across modules. Cross-module use should occur through documented application services, events, or public APIs.

## 10. Critical invariants

1. A batch and its records belong to exactly one tenant.
2. A batch's history remains readable after stage definitions or recipes are revised.
3. Every stage transition and material movement is attributable.
4. A harvest lot can be traced back to its source batch and location.
5. Device readings cannot be reassigned to a tenant by trusting a payload-supplied tenant ID; server-side device registration determines ownership.
6. Duplicate device messages and attendance events do not create duplicate business effects.
7. Plans, forecasts, and recipes are not actual stock consumption or actual production output.
8. Commercial transaction snapshots remain unchanged when catalog prices or descriptions change.
9. Cross-tenant access is never granted because two tenants share a supplier, customer, employee name, or device vendor.
10. A tenant's configured process is versioned and changes do not rewrite past execution records.

## 11. Domain questions requiring owner validation

- Are aggregators and distributors also in scope, beyond baglog manufacturers and cultivation operators?
- Which detailed measurements, machine parameters, quality checks, acceptance criteria, and costing rules are required within the four confirmed baglog production phases?
- What is the smallest unit that must be traceable: batch, rack, baglog, or a configurable combination?
- Which stages are mandatory, optional, repeatable, or tenant-defined?
- Which additional activities and measurements must be captured within each confirmed baglog production stage?
- What are the real-world rules for incubation, transfer, fruiting, harvest cycles, and batch closure?
- How is kumbung capacity measured and maintained?
- Which environmental metrics, sensor models, accuracy, calibration, and sampling frequency are required?
- What are the grading standards, packaging units, shelf-life rules, and rejection reasons?
- Are processed products in scope?
- What inventory valuation and production costing policies are required?
- What are the expected operational volumes and offline conditions?

## 12. Implementation guidance

For the first vertical slice, prefer a small, testable path:
1. tenant-owned site/kumbung registry;
2. cultivation batch creation;
3. configurable or minimally versioned stage definitions;
4. attributed activity and stage-transition history;
5. harvest event linked to batch;
6. tenant isolation tests for every entity and query path.

Add inventory, sales, costing, IoT automation, and attendance integrations as separate increments with their own contracts and acceptance criteria. Do not let the first slice hard-code unresolved agronomic or accounting policy.
