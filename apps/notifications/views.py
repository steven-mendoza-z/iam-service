from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.authentication.throttles import EmailActionThrottle
from apps.notifications.lifecycle import (
    register_user,
    request_email_action,
    reset_password,
    verify_email,
)
from apps.notifications.models import EmailAction
from apps.platforms.models import Platform
from apps.tokens.serializers import (
    EmailActionConsumeSerializer,
    EmailActionRequestSerializer,
    PasswordResetSerializer,
    RegistrationSerializer,
)

GENERIC_ACCEPTED = {"message": "If the request can be completed, an email will be sent."}


class RegistrationView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [EmailActionThrottle]

    def post(self, request):
        serializer = RegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        platform = Platform.objects.filter(
            slug=serializer.validated_data["platform_slug"], status=Platform.Status.ACTIVE
        ).first()
        if platform:
            with transaction.atomic():
                register_user(
                    platform=platform,
                    email=serializer.validated_data["email"],
                    password=serializer.validated_data["password"],
                    display_name=serializer.validated_data.get("display_name", ""),
                    request_id=getattr(request, "request_id", ""),
                )
        return Response(GENERIC_ACCEPTED, status=status.HTTP_202_ACCEPTED)


class EmailActionRequestView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [EmailActionThrottle]
    purpose = None

    def post(self, request):
        serializer = EmailActionRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        platform = Platform.objects.filter(
            slug=serializer.validated_data["platform_slug"], status=Platform.Status.ACTIVE
        ).first()
        if platform:
            request_email_action(
                platform=platform,
                email=serializer.validated_data["email"],
                purpose=self.purpose,
            )
        return Response(GENERIC_ACCEPTED, status=status.HTTP_202_ACCEPTED)


class EmailVerificationRequestView(EmailActionRequestView):
    purpose = EmailAction.Purpose.VERIFY_EMAIL


class PasswordResetRequestView(EmailActionRequestView):
    purpose = EmailAction.Purpose.PASSWORD_RESET


class EmailVerificationView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = EmailActionConsumeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        platform = get_object_or_404(
            Platform,
            slug=serializer.validated_data["platform_slug"],
            status=Platform.Status.ACTIVE,
        )
        verify_email(
            platform=platform,
            raw_token=serializer.validated_data["token"],
            request_id=getattr(request, "request_id", ""),
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class PasswordResetView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = PasswordResetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        platform = get_object_or_404(
            Platform,
            slug=serializer.validated_data["platform_slug"],
            status=Platform.Status.ACTIVE,
        )
        reset_password(
            platform=platform,
            raw_token=serializer.validated_data["token"],
            new_password=serializer.validated_data["new_password"],
            request_id=getattr(request, "request_id", ""),
        )
        return Response(status=status.HTTP_204_NO_CONTENT)
