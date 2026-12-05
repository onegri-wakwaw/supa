# Security Baseline

This is a minimum design baseline, not a completed security assessment.

- Resolve tenant membership and permissions server-side for every request.
- Apply PostgreSQL RLS to tenant-owned tables; runtime DB role must not own protected tables and must not have superuser or BYPASSRLS privileges.
- Set tenant context transaction-locally and clear it automatically at transaction end.
- Test cross-tenant reads, writes, joins, exports, background jobs, WebSockets, and raw SQL.
- Separate platform-operator privileges from tenant-admin privileges; require MFA for privileged accounts.
- Keep secrets outside source control; use TLS for external and device communications.
- Give each device unique credentials and least-privilege MQTT ACLs; support rotation and revocation.
- Validate, authorize, expire, and audit actuator commands; implement local device failsafes.
- Use idempotency and replay/deduplication controls for mobile sync and hardware events.
- Minimize biometric data collection; protect raw attendance events and audit access.
- Record security-relevant actions in append-only or tamper-evident audit storage where feasible.
- Define backup retention, restore tests, incident response, and vulnerability update procedures.
