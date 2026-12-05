import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("platform_core", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="AuditEvent",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("action", models.CharField(max_length=120)),
                ("resource_type", models.CharField(blank=True, max_length=120)),
                ("resource_id", models.CharField(blank=True, max_length=160)),
                ("metadata", models.JSONField(default=dict)),
                ("correlation_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("ip_address", models.GenericIPAddressField(blank=True, null=True)),
                ("user_agent", models.TextField(blank=True)),
                ("occurred_at", models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ("actor", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL)),
                ("tenant", models.ForeignKey(db_index=True, on_delete=django.db.models.deletion.PROTECT, to="platform_core.tenant")),
            ],
            options={"ordering": ("-occurred_at",)},
        ),
        migrations.CreateModel(
            name="IdempotencyRecord",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("key", models.CharField(max_length=160)),
                ("request_hash", models.CharField(max_length=64)),
                ("state", models.CharField(choices=[("processing", "Processing"), ("completed", "Completed")], default="processing", max_length=20)),
                ("response_status", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("response_body", models.JSONField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("expires_at", models.DateTimeField(db_index=True)),
                ("tenant", models.ForeignKey(db_index=True, on_delete=django.db.models.deletion.PROTECT, to="platform_core.tenant")),
            ],
        ),
        migrations.CreateModel(
            name="InboxMessage",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("source", models.CharField(max_length=180)),
                ("message_id", models.CharField(max_length=180)),
                ("payload", models.JSONField(default=dict)),
                ("received_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("processed_at", models.DateTimeField(blank=True, null=True)),
                ("processing_error", models.TextField(blank=True)),
                ("tenant", models.ForeignKey(db_index=True, on_delete=django.db.models.deletion.PROTECT, to="platform_core.tenant")),
            ],
        ),
        migrations.CreateModel(
            name="OutboxEvent",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("event_type", models.CharField(max_length=180)),
                ("schema_version", models.PositiveSmallIntegerField(default=1)),
                ("payload", models.JSONField(default=dict)),
                ("correlation_id", models.UUIDField(blank=True, db_index=True, null=True)),
                ("occurred_at", models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ("available_at", models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ("published_at", models.DateTimeField(blank=True, null=True)),
                ("attempts", models.PositiveIntegerField(default=0)),
                ("last_error", models.TextField(blank=True)),
                ("tenant", models.ForeignKey(db_index=True, on_delete=django.db.models.deletion.PROTECT, to="platform_core.tenant")),
            ],
        ),
        migrations.AddConstraint(
            model_name="idempotencyrecord",
            constraint=models.UniqueConstraint(fields=("tenant", "key"), name="uq_idempotency_tenant_key"),
        ),
        migrations.AddIndex(
            model_name="idempotencyrecord",
            index=models.Index(fields=["tenant", "expires_at"], name="ix_idempotency_tenant_expiry"),
        ),
        migrations.AddConstraint(
            model_name="inboxmessage",
            constraint=models.UniqueConstraint(fields=("tenant", "source", "message_id"), name="uq_inbox_tenant_source_message"),
        ),
        migrations.AddIndex(
            model_name="inboxmessage",
            index=models.Index(fields=["tenant", "received_at"], name="ix_inbox_tenant_received"),
        ),
        migrations.AddIndex(
            model_name="outboxevent",
            index=models.Index(fields=["published_at", "available_at"], name="ix_outbox_pending"),
        ),
        migrations.AddIndex(
            model_name="auditevent",
            index=models.Index(fields=["tenant", "occurred_at"], name="ix_audit_tenant_time"),
        ),
    ]
