# M5.2.1-A3 — R1/R3 POC blocker closure

**Status:** Implemented and verified in the isolated software POC.  
**Verdict:** `POC_BLOCKERS_RESOLVED`  
**Branch:** `feat/m5.2.1-phase-a-esp32-poc`  
**Base HEAD at implementation:** `64309cb78e5725ac474ca699da950ebaad9458a2`  
**Enrollment / physical session:** not performed. This document is implementation evidence, not enrollment authorization.

## Scope

The limited A3 POC accepted R2 (no automatic renewal/rotation) and R5
(host-asserted device UUID). R1 and R3 were mandatory. This closure implements
and tests those two blockers without changing tenant boundaries, ACL scope,
device firmware, running lab services, or the physical device.

## R1 — controlled credential activation

`backend/platform_core/devices/activation.py` adds
`activate_issued_device_credential`. It differs from the low-level M5.1 verifier
boundary by requiring the exact durable issuance intent:

1. The tenant must be active and the device must be visible through an active
   tenant assignment. The credential lookup is joined through that assignment,
   so a foreign tenant cannot resolve it even when the test database role
   bypasses RLS.
2. The device lifecycle must be `pending_registration`, `provisioning`, or
   `active`.
3. The credential must not be revoked, must be currently valid, and must be
   `pending` or already `active`.
4. The intent must belong to the same tenant and device, be `BOUND`, point at
   this exact credential, and match the credential fingerprint, serial, issuer
   reference, validity, and enrollment assignment.
5. The stored public leaf and chain are re-verified against the pinned step-ca
   root. The leaf profile, URI SAN/CN, key usage, EKU, algorithm, validity, and
   CSR public-key binding are re-validated.
6. Status changes to `active` only after all checks pass. A replay of the same
   intent-bound active credential is idempotent and does not duplicate the
   `device.credential.activated` audit event. Rotation is detected for audit
   metadata.

Entry points:

- `POST /api/v1/devices/{device_id}/credentials/{credential_id}/activate/` with
  `{"intent_id": "<uuid>"}` and an `Idempotency-Key`. Requires
  `CanManageTenantDevices`, active tenant context, and the configured pinned root.
- `python manage.py activate_device_credential --tenant-id ... --intent-id ...`
  This derives the bound credential from the intent when `--credential-id` is
  omitted, or validates an explicitly supplied credential/device pairing.

The M5.1 `activate_device_credential` verifier primitive remains as a narrow
internal boundary. It is not exposed by an API or management command, and the
production `StepCaTrustVerifier` does not implement its metadata-only protocol.

## R3 — bounded revocation and active-session termination

Broker plugin (`infrastructure/mqtt/poc/plugin/registry_cert_binding.c`):

- Registers `MOSQ_EVT_TICK` and runs every second.
- Reads each connected client certificate, computes its SHA-256 fingerprint,
  checks certificate validity, and compares it with the current binding table.
- Collects disallowed client IDs during iteration, then force-disconnects them
  with `mosquitto_kick_client_by_clientid(..., false)` so iteration is not
  invalidated and LWT is not emitted.
- Rejects new connections whose certificate is expired or absent from the
  binding table.
- Tracks the last successful authorization load/reload. If the cache exceeds
  `SUPA_MQTT_AUTHORIZATION_TTL_SECONDS` (default 60), it disconnects every client
  and denies new connections. A malformed or missing map on reload replaces the
  table with an empty deny-all state. A malformed map on initial load prevents
  broker startup.

Propagation (`infrastructure/mqtt/poc/physical.sh`, `render_live_registry_acl.py`):

- `physical.sh sync` renders the whole tenant's current ACTIVE credentials through
  `render_mqtt_device_acl`/`render_mqtt_device_certificate_bindings`, writes
  temporary files, atomically replaces the broker files, and sends `SIGHUP`.
- `physical.sh watch` repeats that cycle every
  `MQTT_POC_AUTHORIZATION_SYNC_SECONDS` (default 5). With the one-second plugin
  tick, the design bound from a Registry revocation to session termination is
  about seven seconds, comfortably below 60 seconds.
- If rendering or Registry access fails, the old atomic state is retained only
  until the cache TTL expires; then the broker fails closed. Revoked or expired
  fingerprints cannot reconnect because authentication consults the same map.

`physical.sh bind` now requires an ACTIVE credential. The old PENDING binding path
is no longer the production flow.

## Changed files

- `backend/platform_core/devices/activation.py` (new)
- `backend/platform_core/devices/api.py`
- `backend/platform_core/devices/api_urls.py`
- `backend/platform_core/devices/serializers.py`
- `backend/platform_core/management/commands/activate_device_credential.py` (new)
- `backend/platform_core/tests/test_device_enrollment.py`
- `infrastructure/mqtt/poc/plugin/registry_cert_binding.c`
- `infrastructure/mqtt/poc/render_live_registry_acl.py`
- `infrastructure/mqtt/poc/physical.sh`
- `infrastructure/mqtt/poc/run.sh`
- `infrastructure/mqtt/poc/README.md`
- `docs/architecture/device-registry.md`
- `docs/architecture/device-provisioning.md`
- `docs/architecture/mqtt-broker.md`
- `docs/architecture/mqtt-poc-results.md`
- `docs/milestones/m5-2-1-a3-r1-r3-poc-closure.md` (this document)

## Tests executed

Backend (PostgreSQL test database; runtime-role environment sourced from `.env`):

```bash
POSTGRES_APP_USER="$POSTGRES_USER" POSTGRES_APP_PASSWORD="$POSTGRES_PASSWORD" \
  .venv/bin/python -m pytest \
  backend/platform_core/tests/test_device_enrollment.py \
  backend/platform_core/tests/test_devices.py \
  backend/platform_core/tests/test_enrollment_negative_path.py \
  backend/platform_core/tests/test_enrollment_positive_path.py \
  backend/platform_core/tests/test_step_ca.py -q
```

Result: **89 passed** (device/enrollment suite) and **142 passed** for the full
`backend` suite.

R1 coverage includes positive activation, idempotent replay, wrong/intent-mismatched
credential, tampered stored leaf, expired metadata, quarantined intent, revoked
credential, cross-tenant concealment, missing trust root (503), API permission and
tenant scope, and management-command derivation/rejection.

Firmware tooling:

```bash
cd firmware/m5_2_1_phase_a/tools && ../../../.venv/bin/python -m pytest -q
```

Result: **138 passed, 1 skipped, 68 subtests passed**.

Broker POC:

```bash
PATH=/tmp/opencode/mqtt-shims:$PATH bash infrastructure/mqtt/poc/run.sh
```

The shims provided `mosquitto_pub`/`mosquitto_sub` equivalents because the host
does not ship Mosquitto clients; the broker and plugin were the pinned
`eclipse-mosquitto:2.1.4-alpine` image and the built plugin. Result:
**22 checks passed**, including:

- revoked established session disconnected in **≈1.2 s** after the revocation
  reload (< 60 s);
- malformed binding reload failed closed in **≈50–100 ms** and denied reconnect;
- broker restart with revoked bindings denied the revoked certificate;
- stale authorization cache disconnected an otherwise valid client in
  **≈200–330 ms** with a 4-second test TTL and denied a new connection.

Other checks:

```bash
.venv/bin/ruff check <changed Python files>   # All checks passed
bash -n infrastructure/mqtt/poc/physical.sh   # syntax OK
bash -n infrastructure/mqtt/poc/run.sh        # syntax OK
docker build -q -t supa-mqtt-poc-plugin:test infrastructure/mqtt/poc/plugin
.venv/bin/python -m unittest discover -s infrastructure/mqtt/poc \
  -p "test_render_live_registry_acl.py"       # 9 passed
```

Plugin compile result: image built (sha256 `dd34b34…`); ruff, both shell syntax
checks, and the backend suite were re-run after the final documentation/API
adjustments.

## Final working-tree snapshot

- Branch: `feat/m5.2.1-phase-a-esp32-poc`
- HEAD: `64309cb78e5725ac474ca699da950ebaad9458a2`
- All changes are uncommitted; nothing was staged or pushed.
- No enrollment authorization, issuance intent, CSR submission, certificate
  issuance, MQTT mTLS session, or physical-device change was performed.

## Security and tenant-isolation review

- Activation is tenant-scoped twice: the credential query is joined through an
  active assignment for the caller's tenant, and the intent query includes tenant
  and device filters. A foreign tenant receives `DeviceCredential.DoesNotExist`;
  no cross-tenant fingerprint, serial, or intent data is returned.
- The API derives tenant context from the validated request, never from the
  payload. The supplied `intent_id` cannot select another tenant or device.
- No wildcard ACL expansion was introduced. The renderers still emit only exact
  own-device topics for currently valid ACTIVE credentials with an active
  tenant/device assignment.
- No trust bypass was added. Activation re-verifies chain and profile against the
  pinned root rather than trusting stored metadata.
- The broker remains deny-by-default. Missing, malformed, expired, revoked, or
  stale authorization produces no binding; new connections are denied and
  existing sessions are disconnected.
- Audit events record activation and revocation with tenant, actor, resource,
  correlation ID, and fingerprint/intent metadata without private material.
- Local device control remains independent of internet access; the broker and
  device do not depend on CRL/OCSP reachability for the POC revocation path.

## Remaining limitations

- R2 (automatic renewal/rotation) and R5 (hardware-attested UUID) remain accepted
  POC limitations.
- The physical ESP32 mTLS session has not been executed. The 60-second objective
  is demonstrated with synthetic broker clients, not the board.
- The broker synchronizer is an isolated POC loop, not a production worker,
  outbox consumer, or monitored multi-tenant publisher.
- CRL/OCSP hot reload and production PKI custody remain open.
- The 60-second bound depends on running `physical.sh watch`; if it is not
  running, the cache TTL still forces deny-all but valid devices are also
  disconnected after the TTL.
- No commit, push, staging, enrollment authorization, issuance intent, CSR
  submission, certificate issuance, or physical-device change was performed.

## Verdict

`POC_BLOCKERS_RESOLVED`

R1 and R3 are implemented, tenant-scoped, audited, and covered by positive and
negative tests. The physical A3 session still requires a separate, explicit
enrollment authorization and approval; this verdict does not grant it.
