import re

from rest_framework import serializers

from apps.roles.models import Role, TenantRoleTemplate
from apps.tenants.models import Tenant


class RoleSerializer(serializers.ModelSerializer):
    scope = serializers.ChoiceField(choices=["platform", "tenant"], write_only=True)
    tenant_id = serializers.UUIDField(required=False, allow_null=True)

    class Meta:
        model = Role
        fields = [
            "id",
            "scope",
            "tenant_id",
            "code",
            "name",
            "permissions",
            "status",
            "assignable_by_role_codes",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate(self, attrs):
        platform = self.context["platform"]
        scope = attrs.get(
            "scope", "tenant" if self.instance and self.instance.tenant_id else "platform"
        )
        tenant_id = attrs.get("tenant_id", self.instance.tenant_id if self.instance else None)
        if scope == "platform" and tenant_id:
            raise serializers.ValidationError({"tenant_id": "Global roles cannot have a tenant."})
        if scope == "tenant" and not tenant_id:
            raise serializers.ValidationError({"tenant_id": "Tenant roles require a tenant."})
        tenant = None
        if tenant_id:
            tenant = Tenant.objects.filter(pk=tenant_id, platform=platform).first()
            if tenant is None:
                raise serializers.ValidationError({"tenant_id": "Tenant is unavailable."})
        permissions = attrs.get("permissions", self.instance.permissions if self.instance else [])
        if (
            not isinstance(permissions, list)
            or any(not isinstance(item, str) for item in permissions)
            or len(permissions) != len(set(permissions))
        ):
            raise serializers.ValidationError({"permissions": "Provide unique permission strings."})
        if any(
            not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}", item) for item in permissions
        ):
            raise serializers.ValidationError({"permissions": "Permission format is invalid."})
        if any(
            item.startswith("iam.") and item != "iam.memberships.roles.assign"
            for item in permissions
        ):
            raise serializers.ValidationError({"permissions": "This IAM permission is reserved."})
        if "iam.memberships.roles.assign" in permissions and scope != "tenant":
            raise serializers.ValidationError(
                {"permissions": "Tenant role assignment is only valid on tenant-scoped roles."}
            )
        assignable = attrs.get(
            "assignable_by_role_codes",
            self.instance.assignable_by_role_codes if self.instance else [],
        )
        if (
            not isinstance(assignable, list)
            or any(not isinstance(code, str) for code in assignable)
            or len(assignable) != len(set(assignable))
        ):
            raise serializers.ValidationError(
                {"assignable_by_role_codes": "Provide unique role codes."}
            )
        if any(not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,79}", code) for code in assignable):
            raise serializers.ValidationError(
                {"assignable_by_role_codes": "Role code format is invalid."}
            )
        attrs.pop("tenant_id", None)
        attrs["tenant"] = tenant
        attrs["platform"] = platform
        attrs["scope"] = scope
        return attrs

    def create(self, validated_data):
        validated_data.pop("scope", None)
        return Role.objects.create(**validated_data)

    def update(self, instance, validated_data):
        scope = validated_data.pop("scope", None)
        if scope == "platform":
            validated_data["tenant"] = None
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save()
        return instance

    def to_representation(self, instance):
        result = super().to_representation(instance)
        result["scope"] = "tenant" if instance.tenant_id else "platform"
        result["tenant_id"] = str(instance.tenant_id) if instance.tenant_id else None
        return result


class TenantRoleTemplateSerializer(serializers.ModelSerializer):
    def validate(self, attrs):
        permissions = attrs.get("permissions", [])
        if (
            not isinstance(permissions, list)
            or any(not isinstance(item, str) for item in permissions)
            or len(permissions) != len(set(permissions))
        ):
            raise serializers.ValidationError({"permissions": "Provide unique permission strings."})
        if any(
            not isinstance(item, str)
            or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}", item)
            for item in permissions
        ):
            raise serializers.ValidationError({"permissions": "Permission format is invalid."})
        if any(
            item.startswith("iam.") and item != "iam.memberships.roles.assign"
            for item in permissions
        ):
            raise serializers.ValidationError({"permissions": "This IAM permission is reserved."})
        assignable = attrs.get("assignable_by_role_codes", [])
        if (
            not isinstance(assignable, list)
            or any(not isinstance(code, str) for code in assignable)
            or len(assignable) != len(set(assignable))
        ):
            raise serializers.ValidationError(
                {"assignable_by_role_codes": "Provide unique role codes."}
            )
        if any(
            not isinstance(code, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,79}", code)
            for code in assignable
        ):
            raise serializers.ValidationError(
                {"assignable_by_role_codes": "Role code format is invalid."}
            )
        return attrs

    class Meta:
        model = TenantRoleTemplate
        fields = [
            "id",
            "code",
            "name",
            "permissions",
            "assignable_by_role_codes",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def create(self, validated_data):
        return TenantRoleTemplate.objects.create(
            platform=self.context["platform"], **validated_data
        )


class RoleAssignmentSerializer(serializers.Serializer):
    role_ids = serializers.ListField(child=serializers.UUIDField(), allow_empty=True, max_length=50)

    def validate_role_ids(self, value):
        if len(value) != len(set(value)):
            raise serializers.ValidationError("Role ids must be unique.")
        return value
