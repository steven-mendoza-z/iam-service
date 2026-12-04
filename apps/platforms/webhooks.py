import ipaddress
import socket
from urllib.parse import urlsplit


def validate_webhook_url(url: str) -> None:
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
    ):
        raise ValueError("Use an HTTPS URL without credentials, query parameters, or fragments.")
    try:
        addresses = {
            entry[4][0]
            for entry in socket.getaddrinfo(
                parts.hostname, parts.port or 443, type=socket.SOCK_STREAM
            )
        }
    except socket.gaierror as exc:
        raise ValueError("The webhook hostname must resolve to a public address.") from exc
    if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
        raise ValueError("Webhook URLs cannot target private or local networks.")
