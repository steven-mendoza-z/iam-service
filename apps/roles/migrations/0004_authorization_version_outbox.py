import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("roles", "0003_role_scope_immutable_after_assignment"),
        ("platforms", "0002_platform_settings_platformcredential"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="AuthorizationVersion",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("version", models.PositiveBigIntegerField(default=0)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "platform",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="platforms.platform"
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
            options={"db_table": "iam_authorization_versions"},
        ),
        migrations.AddConstraint(
            model_name="authorizationversion",
            constraint=models.UniqueConstraint(
                fields=("platform", "user"), name="uq_iam_authz_version_user"
            ),
        ),
        migrations.CreateModel(
            name="AuthorizationInvalidationOutbox",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("operation_id", models.UUIDField(default=uuid.uuid4, unique=True)),
                ("event_payload", models.JSONField()),
                ("attempts", models.PositiveIntegerField(default=0)),
                ("next_attempt_at", models.DateTimeField()),
                ("claimed_until", models.DateTimeField(blank=True, null=True)),
                ("claim_token", models.UUIDField(blank=True, null=True)),
                ("delivered_at", models.DateTimeField(blank=True, null=True)),
                ("last_error_code", models.CharField(blank=True, max_length=64)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"db_table": "iam_authorization_invalidation_outbox"},
        ),
        migrations.AddIndex(
            model_name="authorizationinvalidationoutbox",
            index=models.Index(
                fields=["delivered_at", "next_attempt_at"], name="ix_iam_authz_outbox_due"
            ),
        ),
        migrations.AddIndex(
            model_name="authorizationinvalidationoutbox",
            index=models.Index(fields=["claimed_until"], name="ix_iam_authz_outbox_claim"),
        ),
        migrations.CreateModel(
            name="AuthorizationMutationIdempotency",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("actor_key", models.CharField(max_length=255)),
                ("idempotency_key", models.CharField(max_length=128)),
                ("request_fingerprint", models.CharField(max_length=64)),
                ("response_status", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("response_body", models.JSONField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "platform",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="platforms.platform"
                    ),
                ),
            ],
            options={"db_table": "iam_authorization_mutation_idempotency"},
        ),
        migrations.AddConstraint(
            model_name="authorizationmutationidempotency",
            constraint=models.UniqueConstraint(
                fields=("platform", "actor_key", "idempotency_key"),
                name="uq_iam_authz_idempotency_key",
            ),
        ),
    ]
