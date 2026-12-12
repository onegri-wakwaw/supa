import os
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
from psycopg import errors, sql


def check_orm_rls(
    *, tenant_a, tenant_b, user_id, platform_admin_id, module_key, device_a_id, device_b_id
):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

    import django

    django.setup()

    from django.core.exceptions import PermissionDenied
    from django.db import connection, transaction
    from django.utils import timezone

    from platform_core.devices.credentials import (
        activate_device_credential,
        attach_device_credential,
        resolve_mtls_device_principal,
    )
    from platform_core.devices.mqtt_acl import render_mqtt_device_acl
    from platform_core.devices.models import (
        Device,
        DeviceAssignment,
        DeviceCapability,
        DeviceCredential,
        DeviceStatus,
    )
    from platform_core.devices.services import (
        device_row_scope,
        register_device,
        release_device_assignment,
        reassign_device,
        transition_device_lifecycle,
    )
    from platform_core.models import (
        AuditEvent,
        DeviceEnrollmentAuthorization,
        DeviceIssuanceIntent,
        Membership,
        Tenant,
        TenantModuleEntitlement,
        User,
    )
    from platform_core.services import set_module_entitlement
    from platform_core.tenants.services import tenant_database_scope

    try:
        with connection.cursor() as cursor:
            cursor.execute("SET ROLE supa_runtime")

        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SELECT set_config('app.tenant_id', '', true)")
                cursor.execute("SELECT set_config('app.user_id', %s, true)", [str(user_id)])
                cursor.execute("SELECT set_config('app.device_scope_id', '', true)")
            assert Membership.objects.count() == 2
            assert Membership.objects.filter(user_id=user_id).count() == 2
            assert AuditEvent.objects.count() == 0
            assert Device.objects.count() == 0
            assert DeviceAssignment.objects.count() == 0
            assert DeviceCredential.objects.count() == 0
            assert DeviceCapability.objects.count() == 0
            assert DeviceStatus.objects.count() == 0
            assert DeviceEnrollmentAuthorization.objects.count() == 0
            assert DeviceIssuanceIntent.objects.count() == 0

        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SELECT set_config('app.tenant_id', %s, true)", [str(tenant_a)])
                cursor.execute("SELECT set_config('app.user_id', %s, true)", [str(user_id)])
                cursor.execute("SELECT set_config('app.device_scope_id', '', true)")
            assert Membership.objects.count() == 2
            assert Membership.objects.filter(user_id=user_id).count() == 1
            assert Membership.objects.filter(tenant_id=tenant_b).count() == 0
            assert TenantModuleEntitlement.objects.count() == 1
            assert AuditEvent.objects.count() == 1
            assert Device.objects.count() == 1
            assert Device.objects.filter(pk=device_a_id).count() == 1
            assert Device.objects.filter(pk=device_b_id).count() == 0
            assert DeviceAssignment.objects.count() == 1
            assert DeviceAssignment.objects.filter(device_id=device_b_id).count() == 0
            assert DeviceCredential.objects.count() == 1
            assert DeviceCapability.objects.count() == 1
            assert DeviceStatus.objects.count() == 1
            assert DeviceEnrollmentAuthorization.objects.count() == 1
            assert DeviceIssuanceIntent.objects.count() == 1
            assert DeviceEnrollmentAuthorization.objects.filter(tenant_id=tenant_b).count() == 0
            assert DeviceIssuanceIntent.objects.filter(tenant_id=tenant_b).count() == 0

            with device_row_scope(device_b_id):
                assert Device.objects.filter(pk=device_b_id).count() == 1

            platform_actor = User.objects.get(pk=platform_admin_id)
            entitlement = set_module_entitlement(
                tenant_id=tenant_b,
                module_key=module_key,
                enabled=False,
                actor=platform_actor,
            )
            assert entitlement.status == "disabled"
            assert TenantModuleEntitlement.objects.count() == 1

        tenant_a_record = Tenant.objects.get(pk=tenant_a)
        tenant_b_record = Tenant.objects.get(pk=tenant_b)
        tenant_admin = User.objects.get(pk=user_id)
        with transaction.atomic(), tenant_database_scope(tenant_a):
            scoped_device = register_device(
                actor=tenant_admin,
                tenant=tenant_a_record,
                device_identifier=f"rls-service-{uuid.uuid4().hex}",
                device_type="integration_test",
            )
            release_device_assignment(
                actor=tenant_admin,
                tenant=tenant_a_record,
                device_id=scoped_device.id,
            )
        moved_assignment = reassign_device(
            actor=platform_actor,
            device_id=scoped_device.id,
            previous_tenant_id=tenant_a,
            new_tenant_id=tenant_b,
        )
        with transaction.atomic(), tenant_database_scope(tenant_b):
            assert DeviceAssignment.objects.filter(
                pk=moved_assignment.id,
                device=scoped_device,
                tenant=tenant_b_record,
                status="active",
            ).exists()

        class AcceptCertificate:
            def verify_device_certificate(self, *, certificate_metadata):
                return bool(certificate_metadata["certificate_fingerprint"])

        now = timezone.now()
        credential = attach_device_credential(
            actor=platform_actor,
            tenant=tenant_b_record,
            device_id=scoped_device.id,
            certificate_serial_number=f"rls-resolver-{uuid.uuid4().hex}",
            certificate_fingerprint="c" * 64,
            issuer_reference="ca://supa/rls-integration",
            valid_from=now - timedelta(minutes=1),
            expires_at=now + timedelta(days=1),
        )
        activate_device_credential(
            credential_id=credential.id,
            tenant=tenant_b_record,
            verifier=AcceptCertificate(),
            actor=platform_actor,
        )
        transition_device_lifecycle(
            actor=platform_actor,
            tenant=tenant_b_record,
            device_id=scoped_device.id,
            target_status="active",
        )

        # No caller-owned transaction: the resolver itself must retain the RLS
        # tenant setting through all scoped ORM reads.
        assert connection.get_autocommit()
        assert not connection.in_atomic_block
        principal = resolve_mtls_device_principal(
            certificate_fingerprint="c" * 64,
            requested_tenant_id=tenant_b,
        )
        assert principal.device_id == str(scoped_device.id)
        assert principal.tenant_id == str(tenant_b)
        tenant_b_acl = render_mqtt_device_acl(tenant=tenant_b_record)
        assert f"user {scoped_device.id}" in tenant_b_acl
        assert render_mqtt_device_acl(tenant=tenant_a_record) == ""
        try:
            resolve_mtls_device_principal(
                certificate_fingerprint="c" * 64,
                requested_tenant_id=tenant_a,
            )
        except PermissionDenied:
            pass
        else:
            raise AssertionError("Cross-tenant mTLS principal resolution unexpectedly succeeded")
    finally:
        with connection.cursor() as cursor:
            cursor.execute("RESET ROLE")
        connection.close()


def main():
    connection_kwargs = {
        "dbname": os.environ["POSTGRES_DB"],
        "user": os.environ["POSTGRES_USER"],
        "password": os.environ["POSTGRES_PASSWORD"],
        "host": os.getenv("POSTGRES_HOST", "127.0.0.1"),
        "port": os.getenv("POSTGRES_PORT", "5432"),
    }
    runtime_password = os.environ["SUPA_RUNTIME_DB_PASSWORD"]

    with psycopg.connect(**connection_kwargs, autocommit=True) as admin:
        admin.execute(
            sql.SQL(
                "CREATE ROLE supa_runtime LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB "
                "NOCREATEROLE NOINHERIT NOBYPASSRLS"
            ).format(sql.Literal(runtime_password))
        )
        admin.execute("GRANT CONNECT ON DATABASE supa TO supa_runtime")
        admin.execute("GRANT USAGE ON SCHEMA public TO supa_runtime")
        admin.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO supa_runtime")
        admin.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO supa_runtime")

        tenant_a, tenant_b = uuid.uuid4(), uuid.uuid4()
        now = datetime.now(UTC)
        user_email = f"m2-rls-{uuid.uuid4().hex}@example.test"
        module_key = f"m2-rls-{uuid.uuid4().hex[:16]}"

        admin.execute(
            "INSERT INTO platform_core_tenant (id, name, slug, status, created_at, updated_at) "
            "VALUES (%s, %s, %s, 'active', %s, %s), (%s, %s, %s, 'active', %s, %s)",
            (
                tenant_a, "RLS Tenant A", f"rls-a-{tenant_a.hex[:12]}", now, now,
                tenant_b, "RLS Tenant B", f"rls-b-{tenant_b.hex[:12]}", now, now,
            ),
        )
        user_id = admin.execute(
            "INSERT INTO platform_core_user "
            "(password, is_superuser, first_name, last_name, is_staff, is_active, date_joined, email) "
            "VALUES ('!', false, '', '', false, true, %s, %s) RETURNING id",
            (now, user_email),
        ).fetchone()[0]
        other_user_id = admin.execute(
            "INSERT INTO platform_core_user "
            "(password, is_superuser, first_name, last_name, is_staff, is_active, date_joined, email) "
            "VALUES ('!', false, '', '', false, true, %s, %s) RETURNING id",
            (now, f"other-{uuid.uuid4().hex}@example.test"),
        ).fetchone()[0]
        platform_admin_id = admin.execute(
            "INSERT INTO platform_core_user "
            "(password, is_superuser, first_name, last_name, is_staff, is_active, date_joined, email) "
            "VALUES ('!', false, '', '', false, true, %s, %s) RETURNING id",
            (now, f"platform-{uuid.uuid4().hex}@example.test"),
        ).fetchone()[0]
        admin.execute(
            "INSERT INTO platform_core_userplatformrole (role, granted_at, granted_by_id, user_id) "
            "VALUES ('platform_admin', %s, NULL, %s)",
            (now, platform_admin_id),
        )
        admin.execute(
            "INSERT INTO platform_core_membership "
            "(id, role, status, created_at, updated_at, tenant_id, user_id) "
            "VALUES (%s, 'tenant_admin', 'active', %s, %s, %s, %s), "
            "(%s, 'member', 'active', %s, %s, %s, %s), "
            "(%s, 'member', 'active', %s, %s, %s, %s)",
            (
                uuid.uuid4(), now, now, tenant_a, user_id,
                uuid.uuid4(), now, now, tenant_b, user_id,
                uuid.uuid4(), now, now, tenant_a, other_user_id,
            ),
        )
        admin.execute(
            "INSERT INTO platform_core_modulemanifest "
            "(key, name, description, version, minimum_platform_version, status, manifest, installed_at, created_at, updated_at) "
            "VALUES (%s, 'RLS test module', '', '1.0.0', '', 'installed', '{}'::jsonb, %s, %s, %s)",
            (module_key, now, now, now),
        )
        module_id = admin.execute(
            "SELECT id FROM platform_core_modulemanifest WHERE key = %s", (module_key,)
        ).fetchone()[0]
        admin.execute(
            "INSERT INTO platform_core_tenantmoduleentitlement "
            "(status, granted_at, updated_at, granted_by_id, module_id, tenant_id) "
            "VALUES ('enabled', %s, %s, NULL, %s, %s), ('enabled', %s, %s, NULL, %s, %s)",
            (now, now, module_id, tenant_a, now, now, module_id, tenant_b),
        )
        audit_a, audit_b = uuid.uuid4(), uuid.uuid4()
        admin.execute(
            "INSERT INTO platform_core_auditevent "
            "(id, action, resource_type, resource_id, metadata, correlation_id, ip_address, user_agent, occurred_at, actor_id, tenant_id) "
            "VALUES (%s, 'test.created', '', '', '{}'::jsonb, NULL, NULL, '', %s, NULL, %s), "
            "(%s, 'test.created', '', '', '{}'::jsonb, NULL, NULL, '', %s, NULL, %s)",
            (audit_a, now, tenant_a, audit_b, now, tenant_b),
        )
        admin.execute(
            "INSERT INTO platform_core_idempotencyrecord "
            "(id, key, request_hash, state, response_status, response_body, created_at, expires_at, tenant_id) "
            "VALUES (%s, 'same-key', 'hash-a', 'processing', NULL, NULL, %s, %s, %s), "
            "(%s, 'same-key', 'hash-b', 'processing', NULL, NULL, %s, %s, %s)",
            (uuid.uuid4(), now, now, tenant_a, uuid.uuid4(), now, now, tenant_b),
        )
        admin.execute(
            "INSERT INTO platform_core_outboxevent "
            "(id, event_type, schema_version, payload, correlation_id, occurred_at, available_at, published_at, attempts, last_error, tenant_id, claim_token, claimed_until) "
            "VALUES (%s, 'test.event', 1, '{}'::jsonb, NULL, %s, %s, NULL, 0, '', %s, NULL, NULL), "
            "(%s, 'test.event', 1, '{}'::jsonb, NULL, %s, %s, NULL, 0, '', %s, NULL, NULL)",
            (uuid.uuid4(), now, now, tenant_a, uuid.uuid4(), now, now, tenant_b),
        )
        admin.execute(
            "INSERT INTO platform_core_inboxmessage "
            "(id, source, message_id, payload, received_at, processed_at, processing_error, tenant_id) "
            "VALUES (%s, 'test-source', 'message-a', '{}'::jsonb, %s, NULL, '', %s), "
            "(%s, 'test-source', 'message-b', '{}'::jsonb, %s, NULL, '', %s)",
            (uuid.uuid4(), now, tenant_a, uuid.uuid4(), now, tenant_b),
        )

        device_a_id, device_b_id = uuid.uuid4(), uuid.uuid4()
        admin.execute(
            "INSERT INTO platform_core_device "
            "(id, device_identifier, device_type, manufacturer, model, serial_number, firmware_version, metadata, lifecycle_status, created_at, updated_at) "
            "VALUES (%s, 'rls-device-a', 'sensor', '', '', '', NULL, '{}'::jsonb, 'pending_registration', %s, %s), "
            "(%s, 'rls-device-b', 'sensor', '', '', '', NULL, '{}'::jsonb, 'pending_registration', %s, %s)",
            (device_a_id, now, now, device_b_id, now, now),
        )
        admin.execute(
            "INSERT INTO platform_core_deviceassignment "
            "(id, assigned_at, released_at, status, assigned_by_id, released_by_id, device_id, tenant_id) "
            "VALUES (%s, %s, NULL, 'active', NULL, NULL, %s, %s), "
            "(%s, %s, NULL, 'active', NULL, NULL, %s, %s)",
            (uuid.uuid4(), now, device_a_id, tenant_a, uuid.uuid4(), now, device_b_id, tenant_b),
        )
        enrollment_auth_a, enrollment_auth_b = uuid.uuid4(), uuid.uuid4()
        enrollment_intent_a, enrollment_intent_b = uuid.uuid4(), uuid.uuid4()
        assignment_by_device = dict(admin.execute(
            "SELECT device_id, id FROM platform_core_deviceassignment WHERE device_id = ANY(%s)",
            ([device_a_id, device_b_id],),
        ).fetchall())
        assignment_a = assignment_by_device[device_a_id]
        assignment_b = assignment_by_device[device_b_id]
        admin.execute(
            "INSERT INTO platform_core_deviceenrollmentauthorization "
            "(id, token_hash, request_key_hash, expires_at, consumed_at, created_at, "
            "assignment_id, created_by_id, device_id, tenant_id) "
            "VALUES (%s, %s, %s, %s, NULL, %s, %s, NULL, %s, %s), "
            "(%s, %s, %s, %s, NULL, %s, %s, NULL, %s, %s)",
            (
                enrollment_auth_a, "a" * 64, "b" * 64, now + timedelta(minutes=15), now,
                assignment_a, device_a_id, tenant_a,
                enrollment_auth_b, "c" * 64, "d" * 64, now + timedelta(minutes=15), now,
                assignment_b, device_b_id, tenant_b,
            ),
        )
        admin.execute(
            "INSERT INTO platform_core_deviceissuanceintent "
            "(id, idempotency_key_hash, csr_pem, csr_sha256, profile_version, "
            "issuer_request_reference, revocation_request_reference, status, attempts, issuer_reference, "
            "certificate_reference, certificate_serial_number, certificate_fingerprint, "
            "external_credential_reference, last_error_code, recovery_reason_code, "
            "revocation_evidence_reference, created_at, updated_at, "
            "authorization_id, bound_credential_id, device_id, tenant_id, "
            "issued_certificate_pem, issued_chain_pem) "
            "VALUES (%s, %s, 'public synthetic CSR', %s, 'supa-device-v1', %s, %s, 'ready', 0, '', '', '', '', '', '', '', '', "
            "%s, %s, %s, NULL, %s, %s, '', '[]'), "
            "(%s, %s, 'public synthetic CSR', %s, 'supa-device-v1', %s, %s, 'ready', 0, '', '', '', '', '', '', '', '', "
            "%s, %s, %s, NULL, %s, %s, '', '[]')",
            (
                enrollment_intent_a, "e" * 64, "f" * 64, uuid.uuid4(), uuid.uuid4(), now, now,
                enrollment_auth_a, device_a_id, tenant_a,
                enrollment_intent_b, "1" * 64, "2" * 64, uuid.uuid4(), uuid.uuid4(), now, now,
                enrollment_auth_b, device_b_id, tenant_b,
            ),
        )
        credential_a_id, credential_b_id = uuid.uuid4(), uuid.uuid4()
        admin.execute(
            "INSERT INTO platform_core_devicecredential "
            "(id, credential_type, certificate_serial_number, certificate_fingerprint, issuer_reference, valid_from, expires_at, revoked_at, status, external_credential_reference, created_at, device_id) "
            "VALUES (%s, 'mtls_certificate', 'rls-serial-a', %s, 'test-ca', %s, %s, NULL, 'pending', '', %s, %s), "
            "(%s, 'mtls_certificate', 'rls-serial-b', %s, 'test-ca', %s, %s, NULL, 'pending', '', %s, %s)",
            (
                credential_a_id, "a" * 64, now, now + timedelta(days=1), now, device_a_id,
                credential_b_id, "b" * 64, now, now + timedelta(days=1), now, device_b_id,
            ),
        )
        admin.execute(
            "INSERT INTO platform_core_devicecapability "
            "(id, capability_code, capability_version, configuration, created_at, updated_at, device_id) "
            "VALUES (%s, 'temperature.read', '1.0', '{}'::jsonb, %s, %s, %s), "
            "(%s, 'temperature.read', '1.0', '{}'::jsonb, %s, %s, %s)",
            (uuid.uuid4(), now, now, device_a_id, uuid.uuid4(), now, now, device_b_id),
        )
        admin.execute(
            "INSERT INTO platform_core_devicestatus "
            "(id, connection_state, last_seen_at, last_heartbeat_at, firmware_version, health_metadata, updated_at, device_id) "
            "VALUES (%s, 'unknown', NULL, NULL, NULL, '{}'::jsonb, %s, %s), "
            "(%s, 'unknown', NULL, NULL, NULL, '{}'::jsonb, %s, %s)",
            (uuid.uuid4(), now, device_a_id, uuid.uuid4(), now, device_b_id),
        )

        admin.execute("SET ROLE supa_runtime")
        role_flags = admin.execute(
            "SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole "
            "FROM pg_roles WHERE rolname = 'supa_runtime'"
        ).fetchone()
        assert role_flags == (False, False, False, False), role_flags
        protected_tables = [
            "platform_core_membership",
            "platform_core_tenantmoduleentitlement",
            "platform_core_auditevent",
            "platform_core_idempotencyrecord",
            "platform_core_outboxevent",
            "platform_core_inboxmessage",
            "platform_core_device",
            "platform_core_deviceassignment",
            "platform_core_devicecredential",
            "platform_core_devicecapability",
            "platform_core_devicestatus",
            "platform_core_deviceenrollmentauthorization",
            "platform_core_deviceissuanceintent",
        ]
        owned_tables = admin.execute(
            "SELECT count(*) FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND c.relname = ANY(%s) "
            "AND pg_get_userbyid(c.relowner) = 'supa_runtime'",
            (protected_tables,),
        ).fetchone()[0]
        assert owned_tables == 0, owned_tables

        with admin.transaction():
            admin.execute("SELECT set_config('app.tenant_id', '', true)")
            admin.execute("SELECT set_config('app.user_id', %s, true)", (str(user_id),))
            assert admin.execute(
                "SELECT count(*) FROM platform_core_membership WHERE user_id = %s", (user_id,)
            ).fetchone()[0] == 2
            assert admin.execute("SELECT count(*) FROM platform_core_auditevent").fetchone()[0] == 0

        with admin.transaction():
            admin.execute("SELECT set_config('app.tenant_id', %s, true)", (str(tenant_a),))
            admin.execute("SELECT set_config('app.user_id', %s, true)", (str(user_id),))
            checks = {
                "membership": "SELECT count(*) FROM platform_core_membership",
                "entitlement": "SELECT count(*) FROM platform_core_tenantmoduleentitlement",
                "audit": "SELECT count(*) FROM platform_core_auditevent",
                "idempotency": "SELECT count(*) FROM platform_core_idempotencyrecord",
                "outbox": "SELECT count(*) FROM platform_core_outboxevent",
                "inbox": "SELECT count(*) FROM platform_core_inboxmessage",
                "device": "SELECT count(*) FROM platform_core_device",
                "device_assignment": "SELECT count(*) FROM platform_core_deviceassignment",
                "device_credential": "SELECT count(*) FROM platform_core_devicecredential",
                "device_capability": "SELECT count(*) FROM platform_core_devicecapability",
                "device_status": "SELECT count(*) FROM platform_core_devicestatus",
                "device_enrollment_authorization": "SELECT count(*) FROM platform_core_deviceenrollmentauthorization",
                "device_issuance_intent": "SELECT count(*) FROM platform_core_deviceissuanceintent",
            }
            for name, query in checks.items():
                actual = admin.execute(query).fetchone()[0]
                expected = 2 if name == "membership" else 1
                assert actual == expected, f"{name}: expected {expected}, got {actual}"
            assert admin.execute(
                "SELECT count(*) FROM platform_core_membership WHERE tenant_id = %s", (tenant_b,)
            ).fetchone()[0] == 0
            assert admin.execute(
                "SELECT count(*) FROM platform_core_deviceenrollmentauthorization WHERE tenant_id = %s",
                (tenant_b,),
            ).fetchone()[0] == 0
            assert admin.execute(
                "SELECT count(*) FROM platform_core_deviceissuanceintent WHERE tenant_id = %s",
                (tenant_b,),
            ).fetchone()[0] == 0
            for table, row_id in (
                ("platform_core_deviceenrollmentauthorization", enrollment_auth_a),
                ("platform_core_deviceissuanceintent", enrollment_intent_a),
            ):
                try:
                    with admin.transaction():
                        admin.execute(
                            f"UPDATE {table} SET tenant_id = %s WHERE id = %s",
                            (tenant_b, row_id),
                        )
                except errors.InsufficientPrivilege:
                    pass
                else:
                    raise AssertionError(f"{table} cross-tenant UPDATE unexpectedly succeeded")
            try:
                with admin.transaction():
                    admin.execute(
                        "INSERT INTO platform_core_deviceenrollmentauthorization "
                        "(id, token_hash, request_key_hash, expires_at, created_at, assignment_id, device_id, tenant_id) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                        (
                            uuid.uuid4(), "9" * 64, "8" * 64, now + timedelta(minutes=15), now,
                            assignment_a, device_a_id, tenant_b,
                        ),
                    )
            except errors.InsufficientPrivilege:
                pass
            else:
                raise AssertionError("Cross-tenant enrollment authorization INSERT unexpectedly succeeded")
            try:
                with admin.transaction():
                    admin.execute(
                        "INSERT INTO platform_core_deviceenrollmentauthorization "
                        "(id, token_hash, request_key_hash, expires_at, created_at, assignment_id, device_id, tenant_id) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                        (
                            uuid.uuid4(), "7" * 64, "6" * 64, now + timedelta(minutes=15), now,
                            assignment_b, device_b_id, tenant_a,
                        ),
                    )
            except errors.ForeignKeyViolation:
                pass
            else:
                raise AssertionError("Mismatched enrollment authorization tenant/device unexpectedly succeeded")
            try:
                with admin.transaction():
                    admin.execute(
                        "INSERT INTO platform_core_deviceissuanceintent "
                        "(id, idempotency_key_hash, csr_pem, csr_sha256, profile_version, issuer_request_reference, "
                        "revocation_request_reference, status, attempts, issuer_reference, certificate_reference, "
                        "certificate_serial_number, certificate_fingerprint, external_credential_reference, "
                        "last_error_code, recovery_reason_code, revocation_evidence_reference, "
                        "created_at, updated_at, authorization_id, "
                        "device_id, tenant_id, issued_certificate_pem, issued_chain_pem) "
                        "VALUES (%s, %s, 'public synthetic CSR', %s, 'supa-device-v1', %s, %s, 'ready', 0, '', '', '', '', '', '', '', '', "
                        "%s, %s, %s, %s, %s, '', '[]')",
                        (
                            uuid.uuid4(), "5" * 64, "4" * 64, uuid.uuid4(), uuid.uuid4(), now, now,
                            uuid.uuid4(), device_b_id, tenant_a,
                        ),
                    )
            except errors.ForeignKeyViolation:
                pass
            else:
                raise AssertionError("Mismatched issuance intent tenant/device unexpectedly succeeded")
            try:
                with admin.transaction():
                    admin.execute(
                        "UPDATE platform_core_deviceissuanceintent SET bound_credential_id = %s WHERE id = %s",
                        (credential_b_id, enrollment_intent_a),
                    )
            except errors.ForeignKeyViolation:
                pass
            else:
                raise AssertionError("Mismatched bound credential/device pair unexpectedly succeeded")
            admin.execute("SELECT set_config('app.is_platform_admin', 'true', true)")
            assert admin.execute(
                "SELECT count(*) FROM platform_core_auditevent WHERE tenant_id = %s", (tenant_b,)
            ).fetchone()[0] == 0

            try:
                with admin.transaction():
                    admin.execute(
                        "INSERT INTO platform_core_deviceassignment "
                        "(id, assigned_at, released_at, status, assigned_by_id, released_by_id, device_id, tenant_id) "
                        "VALUES (%s, %s, NULL, 'active', NULL, NULL, %s, %s)",
                        (uuid.uuid4(), now, device_b_id, tenant_a),
                    )
            except errors.InsufficientPrivilege:
                pass
            else:
                raise AssertionError("Cross-tenant device assignment INSERT unexpectedly succeeded")

            deleted_assignments = admin.execute(
                "DELETE FROM platform_core_deviceassignment WHERE device_id = %s",
                (device_a_id,),
            ).rowcount
            assert deleted_assignments == 0, "Assignment history DELETE unexpectedly succeeded"
            assert admin.execute(
                "SELECT count(*) FROM platform_core_deviceassignment WHERE device_id = %s",
                (device_a_id,),
            ).fetchone()[0] == 1

            try:
                with admin.transaction():
                    admin.execute(
                        "UPDATE platform_core_device SET device_identifier = 'tampered' WHERE id = %s",
                        (device_a_id,),
                    )
            except errors.RaiseException:
                pass
            else:
                raise AssertionError("Device identifier UPDATE unexpectedly succeeded")

            try:
                with admin.transaction():
                    admin.execute(
                        "INSERT INTO platform_core_auditevent "
                        "(id, action, metadata, occurred_at, tenant_id) "
                        "VALUES (%s, 'cross-tenant.write', '{}'::jsonb, %s, %s)",
                        (uuid.uuid4(), now, tenant_b),
                    )
            except errors.InsufficientPrivilege:
                pass
            else:
                raise AssertionError("Cross-tenant INSERT unexpectedly succeeded")

            try:
                with admin.transaction():
                    admin.execute(
                        "UPDATE platform_core_auditevent SET action = 'tampered' WHERE id = %s",
                        (audit_a,),
                    )
            except errors.RaiseException:
                pass
            else:
                raise AssertionError("Audit event UPDATE unexpectedly succeeded")

            try:
                with admin.transaction():
                    admin.execute(
                        "DELETE FROM platform_core_auditevent WHERE id = %s",
                        (audit_a,),
                    )
            except errors.RaiseException:
                pass
            else:
                raise AssertionError("Audit event DELETE unexpectedly succeeded")

        with admin.transaction():
            admin.execute("SELECT set_config('app.tenant_id', '', true)")
            admin.execute("SELECT set_config('app.user_id', '', true)")
            assert admin.execute("SELECT count(*) FROM platform_core_membership").fetchone()[0] == 0
            assert admin.execute("SELECT count(*) FROM platform_core_auditevent").fetchone()[0] == 0
            for table in (
                "platform_core_device",
                "platform_core_deviceassignment",
                "platform_core_devicecredential",
                "platform_core_devicecapability",
                "platform_core_devicestatus",
                "platform_core_deviceenrollmentauthorization",
                "platform_core_deviceissuanceintent",
            ):
                assert admin.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0

    check_orm_rls(
        tenant_a=tenant_a, tenant_b=tenant_b, user_id=user_id,
        platform_admin_id=platform_admin_id, module_key=module_key,
        device_a_id=device_a_id, device_b_id=device_b_id,
    )
    print("PostgreSQL RLS integration checks passed.")


if __name__ == "__main__":
    main()
