from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from apps.platforms.models import Platform, PlatformCredential

DEFAULT_SCOPES = [
    "platform:tenants:read",
    "platform:tenants:write",
    "platform:users:read",
    "platform:users:write",
    "platform:credentials:rotate",
    "platform:webhooks:read",
    "platform:webhooks:write",
]


class Command(BaseCommand):
    help = "Create a platform and print its initial service credential once."

    def add_arguments(self, parser):
        parser.add_argument("--slug", required=True)
        parser.add_argument("--name", required=True)

    def handle(self, *args, **options):
        try:
            with transaction.atomic():
                platform = Platform.objects.create(slug=options["slug"], name=options["name"])
                _, token = PlatformCredential.issue(platform=platform, scopes=DEFAULT_SCOPES)
        except IntegrityError as exc:
            raise CommandError("A platform with this slug already exists.") from exc

        self.stdout.write(self.style.SUCCESS(f"Platform created: {platform.slug} ({platform.pk})"))
        self.stdout.write("Store this service credential securely; it will not be shown again:")
        self.stdout.write(token)
