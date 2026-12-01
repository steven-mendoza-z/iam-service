from django.apps import AppConfig


class TokensConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.tokens"
    label = "tokens"

    def ready(self):
        from apps.tokens import checks  # noqa: F401
