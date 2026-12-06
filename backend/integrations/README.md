# External integrations

Adapters for external systems live here, separate from tenant business modules.

Expected adapter families include attendance hardware, IoT/MQTT brokers, device gateways, push delivery, and external identity providers. Each adapter translates an external protocol into an application command/event contract.

Security rules:
- Treat all device/broker/provider payloads as untrusted.
- Authenticate devices independently from human sessions.
- Resolve tenant ownership server-side; never trust a tenant identifier supplied by a device as authorization.
- Use idempotency, replay protection, and audit trails for inbound commands.
- Hardware/network failure must not bypass local actuator safety limits.
- Provider secrets remain in deployment secret storage, never in source control or mobile binaries.

Only add deployable adapters when there is a concrete integration to implement.
