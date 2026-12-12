# Platform Device Registry (M5.1)

## Boundary

`backend/platform_core/devices/` owns hardware identity, tenant assignments, credential metadata, declared capabilities, lifecycle, and the latest operational snapshot. A device is a machine principal, never a human user, membership, session, or push-notification endpoint. `PushDevice` remains exclusively a user-owned notification endpoint.

The platform `Device` has a permanent UUID and globally unique, immutable `device_identifier` (enforced by the model/service and a PostgreSQL update trigger). Tenant ownership is represented by a separate `DeviceAssignment`; moving a device therefore preserves its identity and assignment history. Serial numbers are descriptive, not globally unique. M5.1 adds no telemetry history, broker client, command execution, firmware, attendance adapter, gateway, or CA deployment.

## Lifecycle and authorization

Allowed lifecycle values are `pending_registration`, `provisioning`, `active`, `suspended`, `revoked`, and `retired`. Registration creates a pending device. Lifecycle transitions normally go through `transition_device_lifecycle`; assignment release/reassignment also force a transition to `provisioning`. Activation requires an active tenant assignment plus a currently valid, verified mTLS credential. Invalid transitions are rejected. Revoked/retired devices cannot authenticate; retired devices cannot be reactivated. Revocation and retirement revoke attached pending/active credentials. Releasing an assignment revokes all pending/active credentials, retains that history, and returns a non-terminal device to `provisioning`; reassignment repeats this safeguard for legacy releases. The destination tenant must provision and verify a new credential before the device can become active. Revoking the last currently valid credential suspends an active device.

Capabilities describe declared device features; they do not grant authorization. `DeviceStatus` is one latest-state snapshot, not telemetry or heartbeat history.

Tenant device management requires an authenticated platform administrator or an active tenant administrator authorized for the active tenant. Tenant administrators cannot set tenant IDs in registration payloads, change assignments, mint certificates, or activate credentials by bypassing the certificate-verifier service boundary. Platform reassignment requires the previous assignment to have been explicitly released, a different active destination tenant, and a non-revoked/non-retired device. Release and reassignment revoke prior credentials and require reprovisioning before activation in the destination tenant.

## Credentials and secrets

`DeviceCredential` stores certificate serial/fingerprint, issuer reference, validity interval, status, revocation time, and an optional external reference. Private keys are never accepted as credential payloads or persisted/returned by the API; they stay on the device or suitable secure hardware. The platform stores metadata only. Credential history is retained through rotation and revocation. A certificate is usable only when active, not revoked, within its validity interval, associated with an active device, and assigned to the selected tenant.

M5.1 defines `DeviceCertificateVerifier` and `activate_device_credential` as the trusted provisioning/CA integration boundary. M5.1 deliberately does not implement a CA, certificate issuance, broker authentication, or MQTT ACLs. M5.2.1-A3 adds `activate_issued_device_credential`, which activates a `pending` credential only when the caller names the exact durable issuance intent that produced it. The service re-validates the stored leaf and chain against the pinned trust root, re-checks the certificate profile and CSR public-key binding, and requires the intent, credential, device, tenant, active assignment, fingerprint, serial, issuer reference, and validity interval to match. Activation is idempotent for an already-active intent-bound credential and emits one `device.credential.activated` audit event. Failed, expired, revoked, quarantined, cross-tenant, or mismatched issuance can never activate.

## Tenant isolation and RLS

`DeviceAssignment` reads are protected by transaction-local `app.tenant_id`, and missing tenant context returns no rows. Assignment inserts/updates additionally require the trusted service's transaction-local `app.device_scope_id` to match the device; runtime-role deletes are denied to preserve history. Registration, release, and reassignment scope the corresponding device explicitly. Device rows are visible through an active assignment for that tenant; credentials, capabilities, and status are visible only when their parent device row is visible under the same policy. The policies are enabled and forced by migration `0006`; the application does not grant a platform-admin RLS bypass. Platform-wide listing iterates tenant scopes rather than bypassing RLS. The runtime database role remains non-owner, non-superuser, and `NOBYPASSRLS` per the existing M1/M2 setup.

## API (`/api/v1/`)

Tenant routes require a validated active tenant context and normal tenant-admin authorization:

- `GET/POST /devices/` — list/register; registration requires `Idempotency-Key`.
- `GET/PATCH /devices/{device_id}/` — inspect or update allowed descriptive metadata.
- `POST /devices/{device_id}/lifecycle/{provisioning|suspend|reactivate|revoke|retire}/` — validated state transition.
- `GET /devices/{device_id}/assignments/` — history visible to a tenant that held an assignment, including after release.
- `POST /devices/{device_id}/assignments/release/` — explicit release.
- `GET/POST /devices/{device_id}/credentials/` — inspect/attach certificate metadata; private key and external secret reference are not returned.
- `POST /devices/{device_id}/credentials/{credential_id}/activate/` — activate only the credential bound to the supplied `intent_id` after chain/profile/CSR re-validation.
- `POST /devices/{device_id}/credentials/{credential_id}/revoke/` — revoke without deleting history.
- `GET /devices/{device_id}/capabilities/` and `PUT /devices/{device_id}/capabilities/{capability_code}/` — declared capability metadata.

Every write requires an idempotency key and stores/replays its response through the existing tenant-scoped M2 idempotency service. Audit events use the existing append-only audit service and retain actor, tenant, resource, and correlation ID where supplied.

Platform administrators have `GET /platform/devices/` for registry-wide oversight (including released/unassigned identities and their latest assignment state), `GET/POST /platform/tenants/{tenant_id}/devices/` for explicit tenant-scoped registration/listing, and `POST /platform/devices/{device_id}/reassign/` for controlled reassignment. The registry-wide view iterates tenant assignment scopes and uses narrow per-device service scopes; it does not weaken RLS. Platform routes use the existing platform-admin authorization policy.

## M5.2 dependencies and operational limits

Before production device authentication, M5.2 must provide CA/provisioning integration, peer-certificate verification, per-device MQTT authentication and ACL enforcement, tenant/device topic binding, replay/freshness validation, and audited message handling. Commands must remain time-bounded, acknowledged, and safe under cloud outage. None of those transport/actuation features is implemented here. No M5 roadmap exit criteria are changed by this document.
