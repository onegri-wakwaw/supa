from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("platform_core", "0003_tenant_row_level_security"),
    ]

    operations = [
        migrations.AddField(
            model_name="outboxevent",
            name="claim_token",
            field=models.UUIDField(blank=True, db_index=True, null=True),
        ),
        migrations.AddField(
            model_name="outboxevent",
            name="claimed_until",
            field=models.DateTimeField(blank=True, db_index=True, null=True),
        ),
    ]
