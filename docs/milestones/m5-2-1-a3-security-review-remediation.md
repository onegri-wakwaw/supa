# A3 R1/R3 Security Review Remediation

Status: implementation changes staged on `fix/a3-r1-r3-final-security-review`.
This document records the security boundaries and the required lab sequence.
It is not an enrollment approval and does not authorize issuance or MQTT mTLS.

## Broker authorization freshness

- The Mosquitto plugin loads the persisted map only as an input snapshot. Startup
  leaves authorization **stale/deny-all** until a successful SIGHUP reload parses
  a newly atomically-published Registry binding snapshot.
- A malformed, missing, unreadable, overlong, duplicate-fingerprint, noncanonical
  UUID, or trailing-token map fails closed: the live table is emptied and all
  connected clients are disconnected by the next plugin tick.
- Freshness uses `CLOCK_MONOTONIC`, not wall-clock time. The physical broker
  defaults to a 50-second cache TTL; configuration is capped at 55 seconds.
  The one-second revalidation tick leaves a nominal scheduling margin below the
  60-second maximum. A process pause or host scheduling stall can still delay
  callback execution; this is not a hard real-time guarantee.
- The plugin compares the binding file's device, inode, size, mtime, and ctime
  before and after parsing. Only a new, stable atomic snapshot advances the
  authorization freshness clock. A bare/manual SIGHUP with an unchanged file
  cannot refresh the cache. Restarting Mosquitto also does not refresh old data.

## Registry lifecycle before broker binding

The physical A3 device was registered as `pending_registration`. Credential
activation does not itself change device lifecycle. The required order is:

1. Confirm the same tenant assignment remains ACTIVE and the device is
   `pending_registration` or `provisioning`.
2. If still `pending_registration`, transition it to `provisioning` with the
   tenant-scoped `POST /api/v1/devices/{device_id}/lifecycle/provisioning/`
   endpoint and a unique `Idempotency-Key`.
3. Complete the separately approved issuance workflow and bind the returned
   certificate to its durable issuance intent.
4. Activate that exact intent-bound credential using
   `POST /api/v1/devices/{device_id}/credentials/{credential_id}/activate/`
   with the exact `intent_id` and a unique `Idempotency-Key`.
5. Transition `provisioning` to `active` using the lifecycle action endpoint
   `POST /api/v1/devices/{device_id}/lifecycle/reactivate/` (the API maps
   `reactivate` to `active`) with a unique `Idempotency-Key`. The lifecycle
   service requires a currently valid ACTIVE credential and ACTIVE assignment.
6. Run `physical.sh bind`. The renderer only emits a broker binding for an
   ACTIVE device with an ACTIVE assignment and ACTIVE credential.
7. Keep `physical.sh watch` running while connected clients rely on Registry
   authorization. A failed sync leaves the broker's previous state only until
   its monotonic cache TTL expires, after which all clients are disconnected.

Do not skip lifecycle activation: a credential can be ACTIVE while the device
is not yet eligible for MQTT ACL rendering.

## Lock ordering

Credential activation now acquires locks in the same order as assignment
release/reassignment: Device -> active Assignment -> Credential -> IssuanceIntent.
The device queryset explicitly locks only the Device row, then the assignment
is locked separately. This avoids locking joined rows out of order.

## Verification still required

The repository's CI and local integration environment must execute the MQTT
Docker harness, backend PostgreSQL concurrency suite, Ruff, shell syntax checks,
and plugin build. This branch has not been physically run against the user's
broker or ESP32. No Registry row, enrollment authorization, issuance intent,
CSR, certificate, MQTT mTLS session, firewall rule, service, or hardware state
was changed by this remediation.
