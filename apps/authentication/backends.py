from django.contrib.auth import get_user_model
from django.contrib.auth.backends import BaseBackend
from django.contrib.auth.hashers import make_password
from django.core.exceptions import MultipleObjectsReturned, ObjectDoesNotExist

from apps.common.email import normalize_email
from apps.platforms.models import Platform


class PlatformAuthenticationBackend(BaseBackend):
    """Authenticate by email only after resolving the caller's platform."""

    def authenticate(
        self,
        request,
        username=None,
        password=None,
        platform_slug=None,
        platform_id=None,
        **kwargs,
    ):
        email = kwargs.get("email", username)
        if not password or not email or not (platform_slug or platform_id):
            return None

        platform_query = {"slug": platform_slug} if platform_slug else {"id": platform_id}
        try:
            platform = Platform.objects.get(status=Platform.Status.ACTIVE, **platform_query)
        except Platform.DoesNotExist:
            make_password(password)
            return None

        user_model = get_user_model()
        try:
            user = user_model.objects.get(
                platform=platform,
                normalized_email=normalize_email(email),
            )
        except (ObjectDoesNotExist, MultipleObjectsReturned):
            make_password(password)
            return None

        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None

    @staticmethod
    def user_can_authenticate(user) -> bool:
        return getattr(user, "is_active", True)

    def get_user(self, user_id):
        user_model = get_user_model()
        try:
            user = user_model.objects.get(pk=user_id)
        except user_model.DoesNotExist:
            return None
        return user if self.user_can_authenticate(user) else None
