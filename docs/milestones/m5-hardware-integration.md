# M5 — Hardware Integration

M5 builds device identity and safe integration boundaries for hardware. The project-wide M5 exit criteria remain in [Roadmap and Milestones](../roadmap-and-milestones.md); this document records the implementation boundary without changing those criteria.

## M5.1 — Device Identity & Registry

M5.1 establishes a platform-owned hardware identity (`Device`), tenant assignment history (`DeviceAssignment`), mTLS certificate metadata/verification boundary, declared capabilities, lifecycle, and latest status snapshot. It includes tenant/platform-admin APIs, existing append-only audit and idempotency integration, forced tenant-aware RLS, and regression tests. Design and endpoint details are in [Device Registry](../architecture/device-registry.md).

M5.1 does **not** implement a CA, MQTT broker authentication/ACLs, ingestion, telemetry history, command delivery, firmware, attendance adapters, or gateways. No payload-provided device/tenant identity is trusted as an authenticated principal.

## M5.2 and later

M5.2 must implement trusted certificate provisioning and peer verification, device-principal transport authentication, broker ACL/topic binding, and replay/freshness-aware event handling against the registry. Later milestones may add MQTT workers, firmware, attendance vendor adapters, and local gateways within their established integration boundaries. Device commands, if introduced, must be authorized, expiring, acknowledged, audited, and safe during cloud outages.
