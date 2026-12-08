import ipaddress
import socket
from urllib.parse import urlsplit


def resolve_webhook_destination(url: str):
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
        port = parts.port or 443
    except ValueError as exc:
        raise ValueError("The webhook URL contains an invalid port.") from exc
    try:
        addresses = {
            entry[4][0]
            for entry in socket.getaddrinfo(
                parts.hostname, port, type=socket.SOCK_STREAM
            )
        }
    except socket.gaierror as exc:
        raise ValueError("The webhook hostname must resolve to a public address.") from exc
    if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
        raise ValueError("Webhook URLs cannot target private or local networks.")
    return parts, sorted(addresses)


def validate_webhook_url(url: str) -> None:
    resolve_webhook_destination(url)
