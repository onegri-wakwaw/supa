# Operations and Deployment Principles

## Environments

Keep local development, CI, staging, and production isolated. Secrets, databases, broker credentials, signing keys, and storage buckets must not be shared across environments.

## Local development

Docker Compose currently provides PostgreSQL, Redis, and Mosquitto for local dependency services. The current Mosquitto configuration allows anonymous connections and is strictly for local development. Never expose it to a public or untrusted network.

## Production topology

Production topology is intentionally open. Candidate components include:
- reverse proxy / ingress with TLS;
- Django ASGI application and background workers;
- PostgreSQL with tested backups and recovery;
- Redis for cache/channel layer/coordination;
- MQTT broker with TLS, authentication, per-device ACLs, and persistence;
- object storage with tenant-aware authorization;
- monitoring, logs, traces, and alerting.

Do not add infrastructure merely because it appears in this list. Validate the need and operational cost.

## Observability

Use structured logs and propagate request/correlation IDs across API, background jobs, outbox events, MQTT ingestion, and attendance gateways. Record tenant identifiers carefully without logging secrets or sensitive payloads. Metrics should cover request latency/errors, DB pool/lock health, job queue lag, outbox age, MQTT connection/consumer lag, device heartbeat freshness, command expiry/acknowledgement, and attendance synchronization lag.

## Reliability

- Define backup frequency, retention, encryption, RPO, and RTO with the owner.
- Test restoration, not just backup creation.
- Use health/readiness checks that verify dependencies appropriately.
- Make workers and consumers restart-safe and idempotent.
- Plan schema migrations for rolling deploy compatibility.
- Define credential rotation and emergency revocation.
- Keep actuator failsafes local; cloud availability is not a safety system.

## Scaling

Start with a modular monolith and one deployable backend unless measured load or team ownership requires separation. Extract services only with clear data ownership, contract versioning, independent operational need, and a migration/rollback plan.
