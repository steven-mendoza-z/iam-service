from django.db import migrations


def create_guards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(
        """
        CREATE OR REPLACE FUNCTION iam_enforce_role_scope() RETURNS trigger AS $$
        DECLARE related_platform uuid; related_tenant uuid;
        BEGIN
          IF TG_TABLE_NAME = 'iam_roles' THEN
            IF NEW.tenant_id IS NOT NULL THEN
              SELECT platform_id INTO related_platform FROM iam_tenants WHERE id = NEW.tenant_id;
              IF related_platform IS DISTINCT FROM NEW.platform_id THEN
                RAISE EXCEPTION 'role tenant belongs to another platform' USING ERRCODE='check_violation';
              END IF;
            END IF;
          ELSIF TG_TABLE_NAME = 'iam_platform_role_assignments' THEN
            SELECT platform_id INTO related_platform FROM iam_platform_users WHERE id = NEW.user_id;
            IF related_platform IS DISTINCT FROM NEW.platform_id THEN
              RAISE EXCEPTION 'role user belongs to another platform' USING ERRCODE='check_violation';
            END IF;
            SELECT platform_id INTO related_platform FROM iam_roles
              WHERE id = NEW.role_id AND tenant_id IS NULL;
            IF related_platform IS DISTINCT FROM NEW.platform_id THEN
              RAISE EXCEPTION 'global role belongs to another platform' USING ERRCODE='check_violation';
            END IF;
          ELSIF TG_TABLE_NAME = 'iam_tenant_role_assignments' THEN
            SELECT tenant_id, platform_id INTO related_tenant, related_platform
              FROM iam_memberships WHERE id = NEW.membership_id;
            IF NOT EXISTS (SELECT 1 FROM iam_roles WHERE id = NEW.role_id
                           AND tenant_id = related_tenant AND platform_id = related_platform) THEN
              RAISE EXCEPTION 'tenant role scope does not match membership' USING ERRCODE='check_violation';
            END IF;
          END IF;
          RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    schema_editor.execute(
        "CREATE TRIGGER iam_role_platform_guard BEFORE INSERT OR UPDATE OF platform_id, tenant_id "
        "ON iam_roles FOR EACH ROW EXECUTE FUNCTION iam_enforce_role_scope();"
    )
    schema_editor.execute(
        "CREATE TRIGGER iam_platform_role_assignment_guard BEFORE INSERT OR UPDATE OF platform_id, user_id, role_id "
        "ON iam_platform_role_assignments FOR EACH ROW EXECUTE FUNCTION iam_enforce_role_scope();"
    )
    schema_editor.execute(
        "CREATE TRIGGER iam_tenant_role_assignment_guard BEFORE INSERT OR UPDATE OF membership_id, role_id "
        "ON iam_tenant_role_assignments FOR EACH ROW EXECUTE FUNCTION iam_enforce_role_scope();"
    )


def drop_guards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for table, trigger in [
        ("iam_roles", "iam_role_platform_guard"),
        ("iam_platform_role_assignments", "iam_platform_role_assignment_guard"),
        ("iam_tenant_role_assignments", "iam_tenant_role_assignment_guard"),
    ]:
        schema_editor.execute(f"DROP TRIGGER IF EXISTS {trigger} ON {table};")
    schema_editor.execute("DROP FUNCTION IF EXISTS iam_enforce_role_scope();")


class Migration(migrations.Migration):
    dependencies = [("roles", "0001_initial")]
    operations = [migrations.RunPython(create_guards, drop_guards)]
