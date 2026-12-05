from django.db import migrations


TENANT_TABLES = (
    "platform_core_membership",
    "platform_core_tenantmoduleentitlement",
    "platform_core_auditevent",
    "platform_core_idempotencyrecord",
    "platform_core_outboxevent",
    "platform_core_inboxmessage",
)


def enable_tenant_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    with schema_editor.connection.cursor() as cursor:
        for table in TENANT_TABLES:
            policy = f"tenant_scope_{table.removeprefix('platform_core_')}"
            cursor.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
            cursor.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
            if table == "platform_core_membership":
                cursor.execute(
                    f"""
                    CREATE POLICY "{policy}" ON "{table}"
                    USING (
                        tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
                        OR (
                            NULLIF(current_setting('app.tenant_id', true), '') IS NULL
                            AND user_id = NULLIF(current_setting('app.user_id', true), '')::bigint
                        )
                    )
                    WITH CHECK (
                        tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
                    )
                    """
                )
            else:
                cursor.execute(
                    f"""
                    CREATE POLICY "{policy}" ON "{table}"
                    USING (
                        tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
                    )
                    WITH CHECK (
                        tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
                    )
                    """
                )

        cursor.execute(
            """
            CREATE OR REPLACE FUNCTION platform_core_reject_audit_mutation()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                RAISE EXCEPTION 'Audit events are append-only';
            END;
            $$
            """
        )
        cursor.execute(
            """
            CREATE TRIGGER trg_audit_event_append_only
            BEFORE UPDATE OR DELETE ON platform_core_auditevent
            FOR EACH ROW EXECUTE FUNCTION platform_core_reject_audit_mutation()
            """
        )


def disable_tenant_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    with schema_editor.connection.cursor() as cursor:
        cursor.execute("DROP TRIGGER IF EXISTS trg_audit_event_append_only ON platform_core_auditevent")
        cursor.execute("DROP FUNCTION IF EXISTS platform_core_reject_audit_mutation()")
        for table in reversed(TENANT_TABLES):
            policy = f"tenant_scope_{table.removeprefix('platform_core_')}"
            cursor.execute(f'DROP POLICY IF EXISTS "{policy}" ON "{table}"')
            cursor.execute(f'ALTER TABLE "{table}" NO FORCE ROW LEVEL SECURITY')
            cursor.execute(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY')


class Migration(migrations.Migration):
    dependencies = [
        ("platform_core", "0002_persistence_foundation"),
    ]

    operations = [
        migrations.RunPython(enable_tenant_rls, disable_tenant_rls),
    ]
