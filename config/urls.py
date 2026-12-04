from apps.authentication import views as authentication_views
from apps.common import views
from apps.notifications import admin_views as notification_admin_views
from apps.notifications import views as notification_views
from apps.platforms import views as platform_views
from apps.roles import views as role_views
from apps.tokens import views as token_views
from django.urls import path

urlpatterns = [
    path(".well-known/jwks.json", token_views.jwks_view, name="iam-jwks"),
    path("health/live", views.health_live, name="health-live"),
    path("health/ready", views.health_ready, name="health-ready"),
    path("api/v1/auth/sessions/password", token_views.PasswordSessionView.as_view()),
    path("api/v1/auth/registrations", notification_views.RegistrationView.as_view()),
    path(
        "api/v1/auth/email-verification-requests",
        notification_views.EmailVerificationRequestView.as_view(),
    ),
    path("api/v1/auth/email-verifications", notification_views.EmailVerificationView.as_view()),
    path(
        "api/v1/auth/password-reset-requests", notification_views.PasswordResetRequestView.as_view()
    ),
    path("api/v1/auth/password-resets", notification_views.PasswordResetView.as_view()),
    path("api/v1/auth/invitations/accept", notification_admin_views.InvitationAcceptView.as_view()),
    path(
        "api/v1/auth/oauth/google/transactions",
        authentication_views.GoogleTransactionView.as_view(),
    ),
    path("api/v1/auth/oauth/google/callback", authentication_views.GoogleCallbackView.as_view()),
    path("api/v1/auth/sessions/exchanges", authentication_views.GoogleTicketExchangeView.as_view()),
    path("api/v1/auth/tenants", token_views.SelfServiceTenantCreateView.as_view()),
    path("api/v1/auth/sessions/refresh", token_views.RefreshSessionView.as_view()),
    path("api/v1/auth/sessions/current", token_views.RevokeCurrentSessionView.as_view()),
    path(
        "api/v1/auth/sessions/current/tenants",
        token_views.CurrentUserTenantsView.as_view(),
    ),
    path(
        "api/v1/auth/sessions/current/profile",
        token_views.CurrentUserProfileView.as_view(),
    ),
    path(
        "api/v1/auth/sessions/current/tenant-context",
        token_views.CurrentTenantContextView.as_view(),
    ),
    path("api/v1/platform/tenants", platform_views.TenantListCreateView.as_view()),
    path("api/v1/platform/settings", platform_views.PlatformSettingsView.as_view()),
    path("api/v1/platform/oauth/google", authentication_views.GooglePlatformConfigView.as_view()),
    path("api/v1/platform/tenants/<uuid:tenant_id>", platform_views.TenantDetailView.as_view()),
    path("api/v1/platform/users", platform_views.PlatformUserListView.as_view()),
    path("api/v1/platform/users/<uuid:user_id>", platform_views.PlatformUserDetailView.as_view()),
    path(
        "api/v1/platform/tenants/<uuid:tenant_id>/memberships",
        platform_views.MembershipListCreateView.as_view(),
    ),
    path(
        "api/v1/platform/tenants/<uuid:tenant_id>/memberships/<uuid:membership_id>",
        platform_views.MembershipDetailView.as_view(),
    ),
    path("api/v1/platform/roles", role_views.RoleCollectionView.as_view()),
    path("api/v1/platform/roles/<uuid:role_id>", role_views.RoleDetailView.as_view()),
    path(
        "api/v1/platform/tenant-role-templates",
        role_views.TenantRoleTemplateCollectionView.as_view(),
    ),
    path(
        "api/v1/platform/users/<uuid:user_id>/roles",
        role_views.PlatformUserRoleAssignmentView.as_view(),
    ),
    path(
        "api/v1/platform/tenants/<uuid:tenant_id>/memberships/<uuid:membership_id>/roles",
        role_views.TenantMembershipRoleAssignmentView.as_view(),
    ),
    path(
        "api/v1/platform/tenants/<uuid:tenant_id>/invitations",
        notification_admin_views.PlatformInvitationCollectionView.as_view(),
    ),
    path(
        "api/v1/platform/invitations/<uuid:invitation_id>/resends",
        notification_admin_views.InvitationResendView.as_view(),
    ),
    path(
        "api/v1/platform/email-templates/<str:purpose>",
        notification_admin_views.PlatformEmailTemplateView.as_view(),
    ),
    path(
        "api/v1/platform/email-templates/<str:purpose>/test-deliveries",
        notification_admin_views.PlatformEmailTemplateTestView.as_view(),
    ),
    path(
        "api/v1/platform/credentials",
        platform_views.PlatformCredentialCollectionView.as_view(),
    ),
    path(
        "api/v1/platform/credentials/<str:credential_id>",
        platform_views.PlatformCredentialDetailView.as_view(),
    ),
    path("api/v1/platform/webhooks", platform_views.PlatformWebhookCollectionView.as_view()),
    path(
        "api/v1/platform/webhooks/<uuid:webhook_id>",
        platform_views.PlatformWebhookDetailView.as_view(),
    ),
]
