from django.core.exceptions import ValidationError as ModelValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.models import PlatformUser
from apps.audit.models import AuditEvent
from apps.authentication.models import ExternalIdentity
from apps.platforms.models import Platform, PlatformCredential
from apps.tenants.models import Membership, Tenant


class PlatformIsolationTests(TestCase):
    def setUp(self):
        self.platform, self.credential, self.token = self.create_platform("north")
        self.other_platform, _, self.other_token = self.create_platform("south")
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token}")

    @staticmethod
    def create_platform(slug, scopes=None):
        platform = Platform.objects.create(slug=slug, name=slug.title())
        credential, token = PlatformCredential.issue(
            platform=platform,
            scopes=scopes
            or [
                "platform:tenants:read",
                "platform:tenants:write",
                "platform:users:read",
                "platform:users:write",
                "platform:credentials:rotate",
            ],
        )
        return platform, credential, token

    @staticmethod
    def create_user(platform, email):
        return PlatformUser.objects.create_user(
            platform=platform,
            email=email,
            password="Secret123!",
        )

    def test_email_is_unique_within_platform_and_independent_between_platforms(self):
        user = self.create_user(self.platform, " Person@Example.com ")
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.create_user(self.platform, "person@example.COM")

        other_user = self.create_user(self.other_platform, "person@example.com")
        self.assertNotEqual(user.pk, other_user.pk)
        self.assertEqual(user.normalized_email, other_user.normalized_email)

    def test_user_can_join_multiple_tenants_in_the_same_platform(self):
        user = self.create_user(self.platform, "person@example.com")
        first = Tenant.objects.create(platform=self.platform, slug="first", name="First")
        second = Tenant.objects.create(platform=self.platform, slug="second", name="Second")

        Membership.objects.create(platform=self.platform, tenant=first, user=user)
        Membership.objects.create(platform=self.platform, tenant=second, user=user)

        self.assertEqual(user.memberships.count(), 2)

    def test_models_reject_cross_platform_membership_and_identity(self):
        user = self.create_user(self.platform, "person@example.com")
        tenant = Tenant.objects.create(platform=self.other_platform, slug="foreign", name="Foreign")

        with self.assertRaises(ModelValidationError):
            Membership.objects.create(platform=self.platform, tenant=tenant, user=user)
        with self.assertRaises(ModelValidationError):
            ExternalIdentity.objects.create(
                platform=self.other_platform,
                user=user,
                provider="google",
                provider_subject="stable-subject",
            )

    def test_admin_api_hides_foreign_tenants_and_requires_scope(self):
        foreign_tenant = Tenant.objects.create(
            platform=self.other_platform,
            slug="foreign",
            name="Foreign",
        )
        response = self.client.get(f"/api/v1/platform/tenants/{foreign_tenant.pk}")
        self.assertEqual(response.status_code, 404)

        read_only, _, read_only_token = self.create_platform(
            "read-only",
            scopes=["platform:tenants:read"],
        )
        read_only_client = APIClient()
        read_only_client.credentials(HTTP_AUTHORIZATION=f"Bearer {read_only_token}")
        response = read_only_client.post(
            "/api/v1/platform/tenants",
            {"slug": "blocked", "name": "Blocked"},
            format="json",
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(Tenant.objects.filter(platform=read_only).exists())

    def test_suspended_platform_credential_cannot_administer_resources(self):
        self.platform.status = Platform.Status.SUSPENDED
        self.platform.save(update_fields=["status"])

        response = self.client.get("/api/v1/platform/tenants")

        self.assertEqual(response.status_code, 401)

    def test_membership_api_and_audit_are_platform_scoped(self):
        user = self.create_user(self.platform, "person@example.com")
        tenant = Tenant.objects.create(platform=self.platform, slug="first", name="First")
        response = self.client.post(
            f"/api/v1/platform/tenants/{tenant.pk}/memberships",
            {"user_id": str(user.pk), "function": "Grower"},
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["email"], user.email)
        event = AuditEvent.objects.get(action="membership.created")
        self.assertEqual(event.platform_id, self.platform.pk)
        self.assertEqual(event.tenant_id, tenant.pk)

    def test_credential_rotation_shows_secret_once_and_preserves_an_active_credential(self):
        response = self.client.post(
            "/api/v1/platform/credentials",
            {"scopes": ["platform:tenants:read"]},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        new_token = response.data["secret"]
        new_credential = PlatformCredential.objects.get(
            credential_id=response.data["credential_id"]
        )
        self.assertNotEqual(new_credential.secret_hash, new_token)

        response = self.client.delete(
            f"/api/v1/platform/credentials/{self.credential.credential_id}"
        )
        self.assertEqual(response.status_code, 204)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token}")
        self.assertEqual(self.client.get("/api/v1/platform/tenants").status_code, 401)

    def test_duplicate_membership_returns_conflict(self):
        user = self.create_user(self.platform, "person@example.com")
        tenant = Tenant.objects.create(platform=self.platform, slug="first", name="First")
        path = f"/api/v1/platform/tenants/{tenant.pk}/memberships"
        payload = {"user_id": str(user.pk)}

        self.assertEqual(self.client.post(path, payload, format="json").status_code, 201)
        self.assertEqual(self.client.post(path, payload, format="json").status_code, 409)
