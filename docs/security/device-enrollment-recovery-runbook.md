# Device Enrollment and Revocation Recovery Runbook (A2.1)

**Status:** Software-state guidance for the CA-neutral A2.1 slice only. ADR-019 remains **Proposed**. This is not a production CA procedure, deployment runbook, certificate revocation propagation plan, or approval to contact a real issuer.

## Safety rules

- Treat each `DeviceIssuanceIntent` as one durable issuance/recovery transaction. Keep its tenant, device, exact assignment, issuer request reference, and audit correlation intact.
- A device is enrollment-eligible only while its lifecycle is `pending_registration`, `provisioning`, or `active` and the exact authorization assignment is still active for the same tenant and device. `suspended`, `revoked`, `retired`, a released assignment, or a replacement assignment is ineligible.
- Never create a new issuance intent or submit a second signing request to recover an ambiguous outcome. Reconcile only by the original issuer request reference. Retry submission only after authoritative `definitively_not_issued` evidence and a fresh eligibility check.
- Never infer issuance or revocation from a timeout, empty local response, certificate contents alone, or an issuer API error. An issuer adapter must provide authoritative request/certificate references and an explicit outcome.
- Never claim `revoked` unless the issuer authoritatively confirms revocation of the exact issuer/certificate reference, echoes the same revocation reference, and supplies a bounded authoritative evidence reference. No result, transport exception, transient failure, malformed response, mismatched response, or `pending` result is confirmation.
- Do not activate, bind, or replace a certificate during recovery. Keep the registry credential pending; the recovery state is not a production device authorization.

## State handling

| Current state | Safe action | Stop condition |
|---|---|---|
| `ready` | Worker may submit once, using the existing stable issuer request reference, after eligibility check. | If lifecycle or exact assignment is ineligible, the intent is rejected without issuer call. |
| `submitting` | Wait for its lease to expire. | Do not run a parallel submission or infer an outcome while the lease is active. |
| `unknown` | Reconcile the existing issuer request reference. If the device/assignment is no longer eligible, use reconciliation only to discover whether an issued certificate exists; never bind it. | Keep `unknown` if the issuer cannot prove issued or definitively not issued. |
| `issued` | The verified certificate metadata is not yet bound. Recheck lifecycle and exact active assignment under row locks before binding. | If the check fails or binding is unsafe, transition to revocation recovery. |
| `revocation_pending` with no submission timestamp | The software may submit one revoke for the authoritative issuer identity and exact certificate reference, with the stored revocation reference as idempotency key. | If target evidence is missing/inconsistent, quarantine without issuer call. |
| `revocation_pending` after submission, or `revocation_unknown` | Reconcile using the same issuer identity, certificate reference, and revocation reference. | Never submit another revoke after an ambiguous/pending submission. Keep pending/unknown unless confirmed. Only authoritative `definitively_not_submitted` reconciliation permits a new first submission using the unchanged revocation reference. |
| `revoked` | Record as terminal confirmed recovery outcome; retain audit history. | Do not bind or issue a replacement automatically. |
| `quarantined` | Preserve the intent and audit evidence for an authorized human/operator investigation. | Do not infer revocation, retry issuance, or overwrite evidence. |

## Audit and evidence

Audit transitions include actor, tenant, intent resource, correlation ID when supplied, stable issuer request reference, stable revocation request reference, outcome, and safe reason code. Do not include bearer tokens, CSR/private-key material, CA credentials, raw exception text, or other secrets. Use the platform status endpoint only for the current redacted tenant-scoped intent; use the append-only audit record for prior transition history.

For an ambiguous issuer result, capture the intent ID and stable references from the status/audit records and request authoritative reconciliation through the configured adapter owner. If there is no conforming adapter or no authoritative evidence, leave the outcome `unknown` or `quarantined` and escalate; do not improvise a CA API call. `definitively_not_submitted` is accepted only from authoritative reconciliation of the same revocation reference and exact certificate target; it permits one initial revoke attempt, not a replacement certificate or a change of target.

## Explicit limitations

A2.1 implements a CA-neutral service contract and local synthetic tests only. No production issuer, operator authorization workflow, worker/scheduler, CA account, CRL/OCSP publication, broker cache invalidation, MQTT session termination, or maximum revocation propagation time is implemented or selected. `revoked` describes only authoritative issuer confirmation in this software ledger; it does not establish that brokers, clients, caches, or the wider system have observed the revocation.
