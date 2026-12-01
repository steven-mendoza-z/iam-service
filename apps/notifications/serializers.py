from rest_framework import serializers

from apps.notifications.models import EmailTemplate
from apps.notifications.services import validate_template_content
from apps.roles.models import Role


class EmailTemplateSerializer(serializers.ModelSerializer):
    activate = serializers.BooleanField(write_only=True, required=False, default=False)
    subject = serializers.CharField(max_length=200)
    html = serializers.CharField(max_length=100_000)
    text = serializers.CharField(max_length=100_000, required=False, allow_blank=True)

    class Meta:
        model = EmailTemplate
        fields = [
            "id",
            "purpose",
            "version",
            "subject",
            "html",
            "text",
            "status",
            "activate",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "purpose", "version", "status", "created_at", "updated_at"]

    def validate(self, attrs):
        subject = attrs.get("subject", self.instance.subject if self.instance else "")
        html_body = attrs.get("html", self.instance.html if self.instance else "")
        text_body = attrs.get("text", self.instance.text if self.instance else "")
        try:
            validate_template_content(subject, html_body, text_body)
        except ValueError as exc:
            raise serializers.ValidationError({"html": str(exc)}) from exc
        return attrs


class TemplateTestDeliverySerializer(serializers.Serializer):
    recipient = serializers.EmailField()


class InvitationCreateSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    role_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, allow_empty=True, max_length=20
    )

    def validate(self, attrs):
        tenant = self.context["tenant"]
        role_ids = attrs.get("role_ids", [])
        if len(set(role_ids)) != len(role_ids):
            raise serializers.ValidationError({"role_ids": "Role ids must be unique."})
        roles = list(Role.objects.filter(pk__in=role_ids, tenant=tenant, status="active"))
        if len(roles) != len(role_ids):
            raise serializers.ValidationError(
                {"role_ids": "One or more tenant roles are unavailable."}
            )
        if (
            not tenant.platform.settings.get("allow_multiple_tenant_roles", False)
            and len(roles) > 1
        ):
            raise serializers.ValidationError(
                {"role_ids": "This platform permits one tenant role per membership."}
            )
        attrs["roles"] = roles
        return attrs


class InvitationAcceptSerializer(serializers.Serializer):
    token = serializers.CharField(min_length=32, max_length=128, write_only=True)
