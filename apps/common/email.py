"""Email address normalization shared by account lookup and database uniqueness."""


def normalize_email(email: str) -> str:
    """Trim, case-fold the local part, and normalize the domain using IDNA."""
    local_part, separator, domain = email.strip().rpartition("@")
    if not separator or not local_part or not domain:
        return email.strip().casefold()
    normalized_domain = domain.rstrip(".").encode("idna").decode("ascii").lower()
    return f"{local_part.casefold()}@{normalized_domain}"
