# Infrastructure

Deployment assets and local development services belong here.

Planned:
- compose/: local PostgreSQL, Redis, MQTT broker, backend, workers, and reverse proxy.
- containers/: Dockerfiles and image build configuration.
- observability/: metrics, dashboards, logs, traces, and alert rules.
- scripts/: repeatable setup, migration, backup, restore, and smoke-test helpers.

Do not commit secrets or production credentials. Provide safe example environment files with placeholder values only.
