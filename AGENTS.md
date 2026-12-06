# Instructions for AI Agents and Contributors

This file is the repository-level operating contract. Read it before changing code or documentation.

## First steps
1. Read `README.md`.
2. Read `docs/ai-context.md` for the authoritative product and architecture context.
3. Read `docs/architecture/decisions.md` and the relevant architecture/domain documents.
4. Read and follow `docs/standards/naming-conventions.md` for all new identifiers, paths, schemas, contracts, and documentation.
5. Inspect the current branch, working tree, recent commits, and existing implementation before proposing changes.
6. Treat code and tests as the implementation truth; treat approved architecture decisions as the design constraints.

## Non-negotiable boundaries
- Build a multi-tenant platform with a Django modular monolith as the initial backend architecture.
- Business modules are independently bounded. Do not turn them into microservices by default.
- Platform core owns identity, tenant membership, authorization, module catalog/lifecycle, audit, and integration infrastructure.
- A tenant administrator cannot install code, run migrations, or grant platform-level module entitlements.
- Tenant-owned data must be isolated in application authorization and PostgreSQL RLS. Never rely on UI filtering.
- Device identities are distinct from human identities.
- Android is a native Kotlin application, not a WebView wrapper.
- ESP32 integration uses MQTT. Attendance hardware uses vendor adapters and/or a tenant-side gateway.
- Device commands must be authorized, time-bounded, acknowledged, audited, and safe if cloud connectivity is lost.
- Preserve transaction price/terms snapshots so historical documents do not change when master prices change.
- Never expose one tenant's customer, supplier, employee, inventory, or transaction data to another tenant.

## Change discipline
- Do not silently change an accepted architecture decision. Propose an ADR update with rationale, alternatives, migration impact, and rollback strategy.
- Do not invent product requirements. Mark unknowns as open questions and ask for clarification when they block implementation.
- Prefer small, reviewable changes with tests. Avoid unrelated refactors.
- Keep modules behind public application interfaces and versioned events. Do not import another module's private models.
- Every tenant-owned query, background task, export, WebSocket subscription, and integration event must carry validated tenant context.
- Use idempotency for retried writes and at-least-once integrations. Assume messages can be duplicated or delayed.
- Never commit secrets, real credentials, personal data, production exports, or private keys.
- Do not weaken CI, tests, RLS, permissions, TLS, device ACLs, or safety interlocks to make a build pass.
- Keep docs synchronized with behavior. Update relevant docs and ADRs in the same change as architectural behavior.

## Before coding
Write down:
- the user-visible outcome;
- affected module and ownership boundary;
- tenant/security implications;
- data model and migration implications;
- API/event/device contract changes;
- offline/retry/idempotency behavior;
- tests and operational impact.

## Required verification
Run the checks relevant to the change and report exact commands and outcomes. At minimum, do not claim tests or CI passed unless they were actually run and their result was observed. Distinguish local checks, CI checks, and manual review.

For tenant/security work, include positive and negative tests for cross-tenant access, including raw SQL/RLS behavior where relevant. For device work, test duplicate delivery, stale commands, reconnects, and local failsafe behavior. For mobile sync, test retry and conflict behavior.

## Reporting format
At completion, summarize:
1. what changed and why;
2. files/modules affected;
3. decisions made and open questions;
4. tests actually executed and their results;
5. migrations, deployment, or rollback considerations;
6. branch and commit references.

## Scope hygiene
This repository is SUPA. Do not import requirements, naming, data models, or assumptions from another project merely because they exist in prior conversation context. Only requirements explicitly recorded for SUPA in this repository or confirmed by its owner apply.
