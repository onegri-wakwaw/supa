import uuid

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ("platform_core", "0009_deviceissuanceintent_issued_certificate_pem_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="TenantRegistrationApplication",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("business_name", models.CharField(max_length=180)),
                ("business_type", models.CharField(max_length=100)),
                ("contact_phone", models.CharField(blank=True, max_length=40)),
                ("status", models.CharField(choices=[("pending_verification", "Pending email verification"), ("pending_review", "Pending platform review"), ("approved", "Approved"), ("rejected", "Rejected")], db_index=True, default="pending_verification", max_length=32)),
                ("review_reason", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("verified_at", models.DateTimeField(blank=True, null=True)),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("applicant", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="tenant_application", to=settings.AUTH_USER_MODEL)),
                ("reviewed_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="tenant_applications_reviewed", to=settings.AUTH_USER_MODEL)),
                ("tenant", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="registration_applications", to="platform_core.tenant")),
            ],
            options={"ordering": ("-created_at",)},
        ),
        migrations.AddIndex(
            model_name="tenantregistrationapplication",
            index=models.Index(fields=["status", "created_at"], name="ix_regapp_status_created"),
        ),
        migrations.CreateModel(
            name="TenantRegistrationEvent",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("action", models.CharField(max_length=64)),
                ("metadata", models.JSONField(default=dict)),
                ("ip_address", models.GenericIPAddressField(blank=True, null=True)),
                ("user_agent", models.TextField(blank=True)),
                ("occurred_at", models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ("actor", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL)),
                ("application", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="events", to="platform_core.tenantregistrationapplication")),
            ],
            options={"ordering": ("occurred_at",)},
        ),
    ]
