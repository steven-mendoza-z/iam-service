import hashlib
import hmac
import html
import logging
import re
import secrets
import string
from datetime import timedelta
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.utils import timezone

from apps.common.email import normalize_email
from apps.notifications.models import EmailAction, EmailDelivery, EmailTemplate

logger = logging.getLogger(__name__)
ALLOWED_TEMPLATE_VARIABLES = {"display_name", "email", "platform_name", "tenant_name", "action_url"}
_FORBIDDEN_HTML = re.compile(
    r"(?is)<\s*(script|iframe|object|embed|form|svg|math)\b|\bon[a-z]+\s*=|javascript\s*:"
)


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        if data.strip():
            self.parts.append(data.strip())


def validate_template_content(subject, html_body, text_body=""):
    if "\r" in subject or "\n" in subject:
        raise ValueError("Email subject cannot contain line breaks.")
    if _FORBIDDEN_HTML.search(html_body):
        raise ValueError("Email HTML contains an unsupported active element or attribute.")
    formatter = string.Formatter()
    try:
        for template in (subject, html_body, text_body):
            for _, field_name, format_spec, conversion in formatter.parse(template):
                if field_name is None:
                    continue
                if field_name not in ALLOWED_TEMPLATE_VARIABLES or format_spec or conversion:
                    raise ValueError("Email template contains an unsupported variable.")
    except ValueError as exc:
        raise ValueError("Email template syntax is invalid.") from exc


def _render(template, values, *, escape_values):
    output = []
    for literal, field_name, _format_spec, _conversion in string.Formatter().parse(template):
        output.append(literal)
        if field_name is not None:
            value = str(values.get(field_name, ""))
            output.append(html.escape(value, quote=True) if escape_values else value)
    return "".join(output)


def _plain_from_html(html_body):
    parser = _TextExtractor()
    parser.feed(html_body)
    return "\n\n".join(parser.parts)


def _template(platform, purpose):
    return EmailTemplate.objects.filter(platform=platform, purpose=purpose, status="active").first()


def _default_template(purpose):
    defaults = {
        "invite": (
            "Invitation to {platform_name}",
            "<p>You were invited to {tenant_name}.</p>"
            '<p><a href="{action_url}">Accept invitation</a></p>',
        ),
        "verify_email": (
            "Verify your {platform_name} account",
            '<p>Confirm your email address.</p><p><a href="{action_url}">Verify email</a></p>',
        ),
        "password_reset": (
            "Reset your {platform_name} password",
            "<p>Use this link to reset your password.</p>"
            '<p><a href="{action_url}">Reset password</a></p>',
        ),
    }
    return defaults[purpose]


def append_action_params(return_url, params):
    parts = urlsplit(return_url)
    query = parse_qsl(parts.query, keep_blank_values=True)
    query.extend(params.items())
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def _recipient_hash(email):
    return hmac.new(
        str(settings.SECRET_KEY).encode(), normalize_email(email).encode(), hashlib.sha256
    ).hexdigest()


def send_platform_email(
    *, platform, purpose, recipient, return_url, display_name="", tenant_name=""
):
    token = secrets.token_urlsafe(32)
    now = timezone.now()
    EmailAction.objects.filter(
        platform=platform,
        purpose=purpose,
        user__normalized_email=normalize_email(recipient),
        consumed_at__isnull=True,
    ).update(consumed_at=now)
    user = platform.users.filter(normalized_email=normalize_email(recipient)).first()
    if user is None:
        return None
    EmailAction.objects.create(
        platform=platform,
        user=user,
        purpose=purpose,
        token_hash=hashlib.sha256(token.encode()).hexdigest(),
        return_url=return_url,
        expires_at=now
        + timedelta(
            hours=1 if purpose == "verify_email" else 0,
            minutes=30 if purpose == "password_reset" else 0,
        ),
    )
    action_url = append_action_params(
        return_url, {"action": purpose, "platform": platform.slug, "token": token}
    )
    transaction.on_commit(
        lambda: send_templated_email(
            platform=platform,
            purpose=purpose,
            recipient=recipient,
            action_url=action_url,
            display_name=display_name or user.display_name or user.email,
            tenant_name=tenant_name,
        )
    )
    return True


def send_templated_email(
    *,
    platform,
    purpose,
    recipient,
    action_url,
    display_name="",
    tenant_name="",
    template_override=None,
):
    saved = template_override or _template(platform, purpose)
    if saved:
        subject, html_body, text_body = saved.subject, saved.html, saved.text
    else:
        subject, html_body = _default_template(purpose)
        text_body = ""
    values = {
        "display_name": display_name,
        "email": recipient,
        "platform_name": platform.name,
        "tenant_name": tenant_name,
        "action_url": action_url,
    }
    rendered_html = _render(html_body, values, escape_values=True)
    rendered_subject = _render(subject, values, escape_values=False)
    rendered_text = (
        _render(text_body, values, escape_values=False)
        if text_body
        else _plain_from_html(rendered_html)
    )
    _deliver(platform, purpose, recipient, rendered_subject, rendered_text, rendered_html)


def _deliver(platform, purpose, recipient, subject, text_body, html_body):
    result = "success"
    reason = ""
    try:
        message = EmailMultiAlternatives(
            subject=subject,
            body=text_body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[recipient],
        )
        message.attach_alternative(html_body, "text/html")
        message.send(fail_silently=False)
    except Exception as exc:  # SMTP errors can include details; never log their payload.
        result = "failure"
        reason = type(exc).__name__[:48]
        logger.warning(
            "auth_email_delivery_failed", extra={"purpose": purpose, "reason_code": reason}
        )
    EmailDelivery.objects.create(
        platform=platform,
        purpose=purpose,
        recipient_hash=_recipient_hash(recipient),
        result=result,
        reason_code=reason,
    )
