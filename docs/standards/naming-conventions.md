# Naming Conventions

**Status:** Normative project standard  
**Scope:** All source code, schemas, APIs, events, device contracts, infrastructure, tests, and documentation in SUPA.  
**Audience:** Contributors, reviewers, and AI agents.

This standard defines naming rules for new work. It follows the idioms of each technology rather than forcing one syntax everywhere. The same domain concept must, however, retain the same meaning and canonical vocabulary across backend, web, Android, database, and device integrations.

## 1. General rules

1. Prefer clear, descriptive names over abbreviations. Use an abbreviation only when it is widely established in the relevant ecosystem (for example, `API`, `URL`, `ID`, `HTTP`, `MQTT`, `OIDC`).
2. Use English for identifiers in source code, database objects, API fields, event names, MQTT topics, configuration keys, and filenames. User-facing labels may be Indonesian or localized.
3. Use the canonical domain terms in section 11. Do not create synonyms for the same business concept in different layers.
4. Names must communicate ownership and scope. Include `tenant`, `platform`, `device`, or a module/domain qualifier when needed to prevent ambiguity.
5. Avoid names that encode implementation details likely to change, names tied to a person's identity, and vague names such as `data`, `info`, `manager`, or `common` without a meaningful qualifier.
6. Boolean names should read as predicates, commonly `is_`, `has_`, `can_`, or `should_` in Python/JSON and `is`, `has`, `can`, or `should` in Kotlin.
7. Use UTC for persisted event timestamps and include units in measurement names where ambiguity is possible (for example, `temperature_celsius`, `duration_seconds`). Do not encode units in a name if the field's schema already defines the unit unambiguously.
8. Do not rename a public identifier, persisted field, API field, event type, MQTT topic segment, or exported symbol casually. Treat changes as contract changes and provide compatibility/migration handling.

## 2. Repository paths and files

| Area | Convention | Examples |
|---|---|---|
| Directories | lowercase; use the ecosystem's normal separator | `platform_core/`, `production/`, `feature/` |
| Python files | `snake_case.py` | `tenant_membership.py`, `test_tenant_access.py` |
| Kotlin files | `PascalCase.kt`, matching the primary public type where practical | `TenantSessionStore.kt` |
| Documentation | lowercase `kebab-case.md` | `naming-conventions.md`, `domain-boundaries.md` |
| Web templates | descriptive lowercase `snake_case.html` | `tenant_settings.html` |
| CSS | lowercase `kebab-case.css` | `app.css` |
| Configuration | retain the conventional filename and extension of the tool | `pyproject.toml`, `compose.yaml`, `.editorconfig` |

Keep feature code within its owning module/feature directory. Avoid catch-all directories or files when a clear domain owner exists. Follow established framework discovery conventions where filenames are prescribed.

## 3. Python and Django

- Variables, functions, methods, modules, and package names: `snake_case`.
- Classes, Django models, forms, serializers, and exceptions: `PascalCase`.
- Constants: `UPPER_SNAKE_CASE`.
- Private implementation details: one leading underscore where appropriate.
- Django app packages and module directories: lowercase `snake_case`; choose a stable domain-oriented name.
- Model names are singular nouns: `Tenant`, `BaglogLot`, `ProductionRun`.
- QuerySets/managers should describe the records or behavior they expose; avoid generic `Manager` names when a domain-specific name is clearer.
- Functions should describe an action; predicates should read as questions, such as `is_tenant_member()`.
- Exceptions should end in `Error`; abstract base classes may use `Base` only when that distinction is useful.
- Keep one primary responsibility per module. Split large modules by domain responsibility, not arbitrary line count.
- Django migrations retain Django-generated timestamp/sequence naming. Do not manually renumber or rename an applied migration.

Examples:

```python
class ProductionRun(models.Model):
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT)
    started_at = models.DateTimeField()
    is_confirmed = models.BooleanField(default=False)


def confirm_production_run(run_id):
    ...


DEFAULT_PAGE_SIZE = 50
```

## 4. Database and SQL

- Table and column identifiers: lowercase `snake_case`.
- Use singular model/domain nouns in Django model classes. Let Django's normal table naming apply unless an explicit `db_table` is required by an integration or schema contract; do not add custom table names merely for stylistic preference.
- Foreign-key columns use the referenced concept plus `_id`, for example `tenant_id`, `device_id`, `baglog_lot_id`.
- Primary keys use the project's declared identifier policy. Do not independently invent a different key pattern per module.
- Boolean columns use `is_`, `has_`, or another clear predicate prefix.
- Timestamp columns use `_at` (for example `created_at`, `confirmed_at`); date-only columns use `_date`; durations include a unit or a documented unit in the schema.
- Avoid reserved SQL keywords and ambiguous one-letter column names.
- Name indexes and constraints descriptively, using stable prefixes: `idx_` for indexes, `uq_` for unique constraints, `ck_` for checks, and `fk_` for foreign keys. Include table and relevant column/role when useful, and respect PostgreSQL identifier length limits.
- Tenant-owned tables must use the established tenant key and RLS policy conventions. Naming does not replace tenant isolation or authorization.
- Migration filenames follow the framework's generated convention. Never edit an already-applied migration to make its name or contents look cleaner.

Examples:

```sql
tenant_id
created_at
is_active
idx_inventory_stock_tenant_item
uq_tenant_membership_tenant_user
ck_baglog_lot_quantity_nonnegative
```

## 5. HTTP API and JSON contracts

- Public endpoints use the version prefix `/api/v1/`.
- Use plural resource nouns for collections and lowercase kebab-case path segments: `/api/v1/production-runs/`, `/api/v1/baglog-lots/{baglog_lot_id}/`.
- Use HTTP methods to express actions. For domain commands that cannot be represented clearly as resource updates, use an explicit action subresource such as `/confirm/`; do not create arbitrary verb-heavy endpoint names.
- JSON property names use `snake_case` to align with the published SUPA API contract and Python backend. Native clients map these fields to their language conventions explicitly.
- Use stable opaque resource identifiers. Never expose sequential internal IDs as a security boundary.
- Query parameters use `snake_case`; pagination remains `page` and `page_size` unless an established contract specifies otherwise.
- Error codes use stable uppercase `UPPER_SNAKE_CASE` identifiers. Error envelopes retain the documented shape: `error.code`, `error.detail`, and `error.fields`.
- OpenAPI operation IDs should be unique and descriptive, normally `<resource>_<action>` in `snake_case`, for example `production_runs_list` or `baglog_lots_confirm`.
- Do not serialize internal Django model names or database-only fields automatically as a public contract. Define and review request/response schemas deliberately.

Example:

```json
{
  "baglog_lot_id": "opaque-id",
  "tenant_id": "opaque-tenant-id",
  "is_eligible_for_allocation": true
}
```

## 6. Kotlin and Android

- Package names: lowercase, dot-separated, no underscores; retain the repository namespace rooted at `com.supa.mobile`.
- Classes, objects, interfaces, enums, and annotations: `PascalCase`.
- Functions, properties, parameters, and local variables: `camelCase`.
- Compile-time constants: `UPPER_SNAKE_CASE` when declared as constants; ordinary immutable values remain `camelCase`.
- Enum entries: `UPPER_SNAKE_CASE`.
- Composable functions that represent UI elements use `PascalCase` and describe the component or screen, for example `TenantSwitcher()` or `ProductionRunScreen()`.
- ViewModels end in `ViewModel`; repositories end in `Repository`; data sources identify their source; workers end in `Worker`; Room entities/DAOs use clear domain names and the framework's annotations.
- State holders and UI models should include a role suffix when it clarifies their use, such as `TenantUiState` or `ProductionRunUiModel`.
- Use `@SerialName` (or the selected serializer's equivalent) when mapping API `snake_case` names to Kotlin `camelCase`. Keep wire names explicit and stable.
- Tests use descriptive `PascalCase` test classes ending in `Test`; test methods should state the behavior and expected result.

Examples:

```kotlin
package com.supa.mobile.feature.production

data class ProductionRunUiState(
    val isLoading: Boolean,
    val productionRunId: String?,
)

class ProductionRunViewModel

@Composable
fun ProductionRunScreen()
```

## 7. Django Templates, HTML, CSS, and browser scripts

- Template files use lowercase `snake_case.html`, consistent with the current web tree.
- Group templates by application/feature. Reusable fragments should be clearly identifiable and kept near their owning feature.
- HTML `id` attributes use unique, descriptive lowercase kebab-case names.
- CSS classes and custom properties use lowercase kebab-case. Prefer a component-oriented prefix or a consistent BEM-style structure where it improves ownership and prevents collisions.
- Design tokens use a stable namespace such as `--supa-color-*`, `--supa-space-*`, and `--supa-radius-*`.
- JavaScript, if used for progressive enhancement, follows standard `camelCase` for variables/functions and `PascalCase` for classes. Keep it optional and do not introduce a Node.js build/runtime dependency contrary to the accepted web architecture.
- HTML data attributes use `data-` plus lowercase kebab-case, for example `data-tenant-id`.
- Do not use presentation-only class names as application state or authorization controls.

Examples: `tenant-switcher`, `production-run-card__status`, `--supa-color-accent`.

## 8. Events and asynchronous contracts

- Event type names are lowercase dot-separated names: `<domain>.<aggregate>.<past-tense-action>.v<major>`.
- Use past-tense verbs for facts that have already happened; reserve command names for requested actions.
- Event payload fields use JSON `snake_case`.
- Event schema versions are explicit. A backward-incompatible contract change increments the major version; additive compatible changes may remain within the same major version under the contract's compatibility policy.
- Message identifiers, correlation IDs, causation IDs, producer identity, tenant identity, and timestamps use the shared envelope defined in the integration contract.
- Do not put secrets, credentials, or unnecessary personal data in event names or payloads.
- Consumers must be idempotent. Naming consistency does not imply exactly-once delivery.

Example event type: `production.baglog-lot.created.v1`.

## 9. MQTT, IoT, and device identifiers

- Preserve the agreed topic structure exactly: `platform/{tenant_id}/devices/{device_id}/{message_type}`.
- Topic segments and message types use lowercase kebab-case. The currently defined message types include `telemetry`, `heartbeat`, `status`, `command`, `command-acknowledgement`, and `configuration`.
- `tenant_id` and `device_id` are stable opaque identifiers, not display names, usernames, serial numbers, or other personally identifying values.
- Sensor/channel keys use lowercase snake_case in payloads, for example `temperature_celsius`, `relative_humidity_percent`, and `observed_at`.
- Device command names should describe the requested action, be allowlisted, and remain distinct from reported device state.
- Firmware constants follow the language/toolchain conventions; protocol field names follow the wire contract, not source-language casing.
- Broker ACLs must constrain each credential to its assigned tenant/device topics. A well-named topic is not an authorization mechanism.

## 10. Environment, containers, and infrastructure

- Environment variable names: `UPPER_SNAKE_CASE`, grouped with a clear prefix where needed (for example `DJANGO_SECRET_KEY`, `DATABASE_URL`, `MQTT_BROKER_URL`).
- Never commit real secret values. Example values must be unmistakably placeholders.
- Docker Compose service names and container-facing logical identifiers: lowercase kebab-case (for example `backend`, `postgres`, `mqtt-broker`).
- Docker image names and tags should be lowercase. Pin versions according to the dependency policy; do not use mutable tags for production deployments.
- Shell scripts use lowercase kebab-case filenames and conventional uppercase environment variables.
- Infrastructure paths should identify the technology or operational concern, for example `infrastructure/postgres/` and `infrastructure/mqtt/`.
- Retain tool-mandated filenames and naming conventions for CI workflows, Docker, Gradle, and deployment manifests.

## 11. Canonical SUPA domain vocabulary

Use these terms consistently in code, contracts, documentation, and discussions. User-facing Indonesian labels may use the appropriate local wording, but the underlying concept must remain the same.

| Canonical term | Meaning / usage guidance |
|---|---|
| `PlatformAdmin` / Platform Admin | Platform-level operator; distinct from a tenant administrator. |
| `Tenant` | An organization/account boundary on the SaaS platform. |
| `TenantMembership` | A human user's membership and role relationship within one tenant. |
| `TenantAdmin` / Tenant Admin | Administrator limited to their own tenant. |
| `DeviceIdentity` | Machine principal for a registered device; never a human user identity. |
| `Module` | Independently bounded business capability with platform-controlled installation and tenant entitlement. |
| `Baglog` | The cultivation substrate block; use this spelling consistently. |
| `BaglogLot` | A traceable lot of baglog with provenance and lifecycle. |
| `ProductionRun` | A manufacturing run; it may contain multiple phase batches. |
| `MixingBatch` | A batch in the Mixing phase. |
| `LoggingBatch` | A batch in the Logging (compaction) phase. Do not use this to mean application logs. |
| `Sterilization` | The production phase for sterilizing baglog. |
| `Inoculation` | The recorded activity/stage in which spawn is introduced. |
| `Incubation` | The recorded growth period after inoculation. |
| `Kumbung` | The cultivation room/house. Keep the Indonesian domain term; do not casually replace it with `Warehouse` or `Building`. |
| `HarvestBatch` | A traceable harvest record/batch. |
| `Customer` / `Supplier` | Business-party roles/relationships. Global human identity does not make tenant-specific commercial relationships global. |

Do not create a second model or field vocabulary for the same concept merely because a different client or module consumes it. If a genuinely distinct concept is needed, document the distinction in the relevant domain specification before introducing a new name.

## 12. Tests, fixtures, and test data

- Python test files: `test_<subject>.py`; test functions: `test_<behavior>_<expected_result>()`.
- Kotlin test classes: `<Subject>Test`; methods should describe the scenario and expected outcome.
- Test fixtures/factories should identify the domain object and intent, for example `tenant_factory`, `baglog_lot_payload`, or `valid_device_telemetry`.
- Prefer deterministic, synthetic test data. Never use production customer, employee, supplier, biometric, device credential, or transaction data.
- Name integration/security tests so their boundary is explicit, for example `test_tenant_cannot_read_other_tenant_stock`.
- Keep test naming aligned with the behavior under test, not the implementation method being called.

## 13. Git branches and commits

- Branch names use lowercase kebab-case with a short type prefix: `feat/`, `fix/`, `docs/`, `refactor/`, `test/`, `chore/`.
- Keep a branch focused on one coherent change. Include a domain qualifier when useful, for example `docs/naming-conventions`.
- Commit messages use Conventional Commits: `<type>(<optional-scope>): <imperative summary>`.
- Common types: `feat`, `fix`, `docs`, `refactor`, `test`, `build`, `ci`, `chore`.
- Use a scope when it adds useful context, such as `docs(standards): add naming conventions`.
- Do not include issue numbers or milestone labels in identifiers unless the repository workflow explicitly requires them.

## 14. Formatting and enforcement

- Follow `.editorconfig` for character encoding, line endings, final newlines, and indentation.
- Follow the formatter, linter, compiler, and framework conventions already configured for the affected area. Tool configuration takes precedence over stylistic examples in this document where the tool mandates a format.
- This document is a review standard; it does not claim that every rule is automatically lint-enforced.
- Do not introduce a new formatter, linter, code generator, or frontend build tool solely to enforce naming without a separate justification and owner-approved scope.
- When existing code conflicts with this standard, do not perform a broad rename automatically. New code should follow this standard; legacy names should be changed only with an explicit compatibility, migration, and review plan.

## 15. Exceptions and changes to this standard

A framework-mandated name, third-party protocol, vendor SDK, external API, or existing public contract may require a different spelling. Keep the external name at the boundary and map it to SUPA's canonical internal name where practical.

Any intentional exception must:
1. be limited to the smallest necessary scope;
2. explain the external/framework constraint;
3. document the mapping to the canonical SUPA term;
4. include compatibility and security implications where applicable.

Propose material changes to this standard through a focused pull request. If a naming change alters an accepted architecture or public contract, update the relevant contract/specification and ADR as required. Do not silently redefine domain vocabulary.
