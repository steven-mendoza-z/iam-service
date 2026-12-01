from rest_framework import serializers

from apps.accounts.models import PlatformUser
from apps.tenants.models import Membership, Tenant


class TenantSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tenant
        fields = ["id", "slug", "name", "status", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class PlatformUserSerializer(serializers.ModelSerializer):
    class Meta:
        model = PlatformUser
        fields = [
            "id",
            "email",
            "display_name",
            "is_active",
            "is_suspended",
            "email_verified_at",
            "created_at",
        ]
        read_only_fields = ["id", "email", "is_suspended", "email_verified_at", "created_at"]


class MembershipSerializer(serializers.ModelSerializer):
    user_id = serializers.UUIDField()
    email = serializers.EmailField(source="user.email", read_only=True)

    class Meta:
        model = Membership
        fields = ["id", "user_id", "email", "status", "function", "joined_at"]
        read_only_fields = ["id", "status", "joined_at"]

    def validate_user_id(self, value):
        if not PlatformUser.objects.filter(pk=value, platform=self.context["platform"]).exists():
            raise serializers.ValidationError("User does not exist in this platform.")
        return value


class PlatformSettingsSerializer(serializers.Serializer):
    allow_multiple_global_roles = serializers.BooleanField(required=False)
    allow_multiple_tenant_roles = serializers.BooleanField(required=False)
    allow_self_service_tenant_creation = serializers.BooleanField(required=False)
    self_service_owner_template_id = serializers.UUIDField(required=False, allow_null=True)
    auth_action_redirect_uri = serializers.URLField(max_length=2048, required=False)
    allowed_redirect_uris = serializers.ListField(
        child=serializers.URLField(max_length=2048), required=False, max_length=50
    )

    def validate_self_service_owner_template_id(self, value):
        if value is None:
            return None
        from apps.roles.models import TenantRoleTemplate

        if not TenantRoleTemplate.objects.filter(
            pk=value, platform=self.context["platform"]
        ).exists():
            raise serializers.ValidationError("Tenant role template is unavailable.")
        return str(value)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Provide at least one supported setting.")
        if "allowed_redirect_uris" in attrs and len(set(attrs["allowed_redirect_uris"])) != len(
            attrs["allowed_redirect_uris"]
        ):
            raise serializers.ValidationError({"allowed_redirect_uris": "URLs must be unique."})
        redirect_uri = attrs.get(
            "auth_action_redirect_uri",
            self.context["platform"].settings.get("auth_action_redirect_uri"),
        )
        allowed_uris = attrs.get(
            "allowed_redirect_uris",
            self.context["platform"].settings.get("allowed_redirect_uris", []),
        )
        if redirect_uri and redirect_uri not in allowed_uris:
            raise serializers.ValidationError(
                {"auth_action_redirect_uri": "The action URL must be in allowed_redirect_uris."}
            )
        return attrs
