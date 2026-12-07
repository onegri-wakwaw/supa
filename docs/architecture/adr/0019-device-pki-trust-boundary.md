# ADR-019: Device PKI trust boundary and enrollment ownership

- **Status:** Proposed
- **Date:** 2026-12-07
- **Decision owners:** SUPA Product Owner / security operator
- **Scope:** device enrollment authorization, CA trust boundary, and Registry binding

## Context

The M5.1 Device Registry stores immutable device identity, tenant assignment history, credential metadata, and lifecycle. M5.2.0 validated Mosquitto certificate-CN mapping and a deny-by-default topic policy, but did not establish CA custody or production enrollment. M5.2.1-A2/A2.1 add a CA-neutral software contract for platform-authorized single-use enrollment, strict CSR/certificate validation, durable issuance/revocation references, lifecycle and exact-assignment rechecks, same-reference issuance/revocation reconciliation, and binding verified public metadata only through the existing pending `DeviceCredential` path.

This software boundary does not select a CA, bootstrap trust anchor, production operator, issuance API, deployment, or physical provisioning path. In particular, a CA API that accepts a request is not sufficient: after a lost response, the adapter must authoritatively reconcile the same stable request reference. It may permit retry only after establishing that no certificate was issued and no earlier request can still complete.

## Proposed direction

1. Keep the Device Registry and tenant assignment as the application authorization source of truth.
2. Require a platform-authorized, time-bounded, single-use enrollment grant bound to one immutable device and active tenant assignment.
3. Keep device private keys on the device or suitable secure hardware; store neither private keys nor plaintext enrollment bearer tokens in SUPA.
4. Validate proof of possession, device identity, key parameters, certificate constraints, and configured issuer-chain trust before binding certificate metadata.
5. Attach only verified metadata through the existing credential service and leave the credential pending until the existing verifier and activation flow succeeds.
6. Use a recoverable, CA-neutral issuer adapter keyed by one durable request reference. Unknown outcomes remain unknown; never blindly resubmit. A successful issuance response must carry issuer-authoritative exact-certificate identity, not merely a leaf response.
7. Recheck eligible lifecycle and the authorization's exact active assignment before issuance, before certificate validation/binding, and while binding. If an issued certificate cannot safely be bound, use its authoritative issuer/certificate reference and one durable revocation reference; reconcile after ambiguous outcomes and record `revoked` only on matching authoritative confirmation with evidence. Missing target evidence or definitive revocation rejection is quarantined.
8. Keep CA signing keys, trust-anchor custody, and production operator controls outside Django, PostgreSQL, repository, and broker processes.
9. Preserve tenant RLS, append-only audit, current assignment/lifecycle checks, and deny-by-default device transport authorization.

These are proposed security boundaries, not a production CA/operator decision. A2's software implementation does not itself accept or activate this ADR.

## Decision deferred

The following decisions remain open for the owners and security operator:

- CA/PKI product and custody model (step-ca and Vault PKI remain candidates only; neither is selected).
- Bootstrap trust anchor and authorization-token delivery/channel.
- Production issuer API/adapter and demonstrated lost-response idempotency/reconciliation guarantee.
- Root/intermediate lifecycle, renewal, CA-specific revocation mechanism, CRL/OCSP and broker propagation, and maximum propagation time. A2.1's internal recovery state does not establish production revocation effectiveness.
- Manufacturing enrollment, device replacement/recovery, and hardware-backed key availability.
- Production deployment, operator separation, audit retention, monitoring, and incident response.

No production issuance, CA configuration, signing-key operation, device provisioning, or hardware security change is authorized by this proposed ADR.

## Related documents

- [Device Certificate Provisioning](../device-provisioning.md)
- [Device Registry](../device-registry.md)
- [M5.2.1-A2 Secure Enrollment Vertical Slice](../../milestones/m5-2-1-a2-secure-enrollment.md)
- [A2.1 Device Enrollment and Revocation Recovery Runbook](../../security/device-enrollment-recovery-runbook.md)
- [M5.2.1 Phase A POC](../../milestones/m5-2-1-phase-a-poc.md)
