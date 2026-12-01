from django.core.checks import Error, register
from django.core.exceptions import ImproperlyConfigured

from apps.tokens.keys import _load_keys


@register()
def check_signing_keys(app_configs, **kwargs):
    try:
        _load_keys()
    except (ImproperlyConfigured, OSError, ValueError, TypeError, AttributeError) as exc:
        return [Error(str(exc), id="tokens.E001")]
    return []
