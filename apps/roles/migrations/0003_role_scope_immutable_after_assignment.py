from django.db import migrations


def add_scope_guard(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(
        """
        CREATE OR REPLACE FUNCTION iam_prevent_assigned_role_scope_change() RETURNS trigger AS $$
        BEGIN
          IF (NEW.platform_id IS DISTINCT FROM OLD.platform_id
              OR NEW.tenant_id IS DISTINCT FROM OLD.tenant_id)
             AND (
               EXISTS (SELECT 1 FROM iam_platform_role_assignments WHERE role_id = OLD.id)
               OR EXISTS (SELECT 1 FROM iam_tenant_role_assignments WHERE role_id = OLD.id)
             ) THEN
            RAISE EXCEPTION 'assigned role scope is immutable' USING ERRCODE='check_violation';
          END IF;
          RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    schema_editor.execute(
        """
        CREATE TRIGGER iam_assigned_role_scope_immutable
        BEFORE UPDATE OF platform_id, tenant_id ON iam_roles
        FOR EACH ROW EXECUTE FUNCTION iam_prevent_assigned_role_scope_change();
        """
    )


def drop_scope_guard(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute("DROP TRIGGER IF EXISTS iam_assigned_role_scope_immutable ON iam_roles;")
    schema_editor.execute("DROP FUNCTION IF EXISTS iam_prevent_assigned_role_scope_change();")


class Migration(migrations.Migration):
    dependencies = [("roles", "0002_role_scope_guards")]
    operations = [migrations.RunPython(add_scope_guard, drop_scope_guard)]
