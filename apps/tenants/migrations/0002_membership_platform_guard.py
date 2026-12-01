from django.db import migrations


def add_guard(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(
        """
        CREATE OR REPLACE FUNCTION iam_enforce_same_platform() RETURNS trigger AS $$
        DECLARE
            related_platform uuid;
            relation_exists boolean;
        BEGIN
            IF TG_TABLE_NAME = 'iam_memberships' THEN
                SELECT platform_id INTO related_platform FROM iam_tenants WHERE id = NEW.tenant_id;
                IF related_platform IS DISTINCT FROM NEW.platform_id THEN
                    RAISE EXCEPTION 'membership tenant belongs to another platform'
                        USING ERRCODE = 'check_violation';
                END IF;
            ELSIF TG_TABLE_NAME = 'iam_tenants' THEN
                SELECT EXISTS(
                    SELECT 1 FROM iam_memberships
                    WHERE tenant_id = NEW.id AND platform_id <> NEW.platform_id
                ) INTO relation_exists;
                IF relation_exists THEN
                    RAISE EXCEPTION 'tenant platform cannot change while memberships exist'
                        USING ERRCODE = 'check_violation';
                END IF;
                RETURN NEW;
            ELSIF TG_TABLE_NAME = 'iam_platform_users' THEN
                SELECT EXISTS(
                    SELECT 1 FROM iam_memberships
                    WHERE user_id = NEW.id AND platform_id <> NEW.platform_id
                ) INTO relation_exists;
                IF relation_exists THEN
                    RAISE EXCEPTION 'user platform cannot change while memberships exist'
                        USING ERRCODE = 'check_violation';
                END IF;
                SELECT EXISTS(
                    SELECT 1 FROM iam_external_identities
                    WHERE user_id = NEW.id AND platform_id <> NEW.platform_id
                ) INTO relation_exists;
                IF relation_exists THEN
                    RAISE EXCEPTION 'user platform cannot change while external identities exist'
                        USING ERRCODE = 'check_violation';
                END IF;
                RETURN NEW;
            END IF;
            SELECT platform_id INTO related_platform
              FROM iam_platform_users WHERE id = NEW.user_id;
            IF related_platform IS DISTINCT FROM NEW.platform_id THEN
                RAISE EXCEPTION 'identity user belongs to another platform'
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    schema_editor.execute(
        "CREATE TRIGGER iam_membership_same_platform "
        "BEFORE INSERT OR UPDATE OF platform_id, tenant_id, user_id ON iam_memberships "
        "FOR EACH ROW EXECUTE FUNCTION iam_enforce_same_platform();"
    )
    schema_editor.execute(
        "CREATE TRIGGER iam_tenant_platform_immutable "
        "BEFORE UPDATE OF platform_id ON iam_tenants "
        "FOR EACH ROW EXECUTE FUNCTION iam_enforce_same_platform();"
    )
    schema_editor.execute(
        "CREATE TRIGGER iam_user_platform_consistency "
        "BEFORE UPDATE OF platform_id ON iam_platform_users "
        "FOR EACH ROW EXECUTE FUNCTION iam_enforce_same_platform();"
    )


def remove_guard(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute("DROP TRIGGER IF EXISTS iam_membership_same_platform ON iam_memberships;")
    schema_editor.execute("DROP TRIGGER IF EXISTS iam_tenant_platform_immutable ON iam_tenants;")
    schema_editor.execute(
        "DROP TRIGGER IF EXISTS iam_user_platform_consistency ON iam_platform_users;"
    )
    schema_editor.execute("DROP FUNCTION IF EXISTS iam_enforce_same_platform();")


class Migration(migrations.Migration):
    dependencies = [("tenants", "0001_initial")]
    operations = [migrations.RunPython(add_guard, remove_guard)]
