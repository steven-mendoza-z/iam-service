from django.db import migrations


def add_guard(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(
        """
        CREATE TRIGGER iam_external_identity_same_platform
        BEFORE INSERT OR UPDATE OF platform_id, user_id ON iam_external_identities
        FOR EACH ROW EXECUTE FUNCTION iam_enforce_same_platform();
        """
    )


def remove_guard(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(
        "DROP TRIGGER IF EXISTS iam_external_identity_same_platform ON iam_external_identities;"
    )


class Migration(migrations.Migration):
    dependencies = [
        ("authentication", "0001_initial"),
        ("tenants", "0002_membership_platform_guard"),
    ]
    operations = [migrations.RunPython(add_guard, remove_guard)]
