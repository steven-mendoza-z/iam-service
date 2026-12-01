from rest_framework import serializers


class PasswordLoginSerializer(serializers.Serializer):
    platform_slug = serializers.SlugField(max_length=80)
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(trim_whitespace=False, write_only=True)
    tenant_id = serializers.UUIDField(required=False, allow_null=True)


class RefreshTokenSerializer(serializers.Serializer):
    refresh_token = serializers.CharField(min_length=32, max_length=128, write_only=True)


class TenantContextSerializer(RefreshTokenSerializer):
    tenant_id = serializers.UUIDField(required=True, allow_null=True)


class SelfServiceTenantSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    slug = serializers.SlugField(max_length=80)
    refresh_token = serializers.CharField(min_length=32, max_length=128, write_only=True)


class GoogleTransactionSerializer(serializers.Serializer):
    platform_slug = serializers.SlugField(max_length=80)
    return_url = serializers.URLField(max_length=2048)
    code_challenge = serializers.RegexField(r"^[A-Za-z0-9_-]{43}$", max_length=128)
    code_challenge_method = serializers.ChoiceField(choices=["S256"])


class GoogleTicketExchangeSerializer(serializers.Serializer):
    ticket = serializers.CharField(min_length=32, max_length=128, write_only=True)
    code_verifier = serializers.RegexField(r"^[A-Za-z0-9._~-]{43,128}$", write_only=True)


class OAuthProviderConfigSerializer(serializers.Serializer):
    mode = serializers.ChoiceField(choices=["shared", "platform"])
    client_id = serializers.CharField(max_length=255, required=False, allow_blank=True)
    client_secret = serializers.CharField(max_length=2048, required=False, write_only=True)

    def validate(self, attrs):
        if attrs["mode"] == "platform" and (
            not attrs.get("client_id") or not attrs.get("client_secret")
        ):
            raise serializers.ValidationError(
                {"client_secret": "Provide client_id and client_secret for platform mode."}
            )
        if attrs["mode"] == "shared" and (attrs.get("client_id") or attrs.get("client_secret")):
            raise serializers.ValidationError("Shared mode does not accept platform credentials.")
        return attrs


class RegistrationSerializer(serializers.Serializer):
    platform_slug = serializers.SlugField(max_length=80)
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(min_length=12, max_length=128, write_only=True)
    display_name = serializers.CharField(max_length=200, required=False, allow_blank=True)


class EmailActionRequestSerializer(serializers.Serializer):
    platform_slug = serializers.SlugField(max_length=80)
    email = serializers.EmailField(max_length=254)


class EmailActionConsumeSerializer(serializers.Serializer):
    platform_slug = serializers.SlugField(max_length=80)
    token = serializers.CharField(min_length=32, max_length=128, write_only=True)


class PasswordResetSerializer(EmailActionConsumeSerializer):
    new_password = serializers.CharField(min_length=12, max_length=128, write_only=True)
