"""Shared endpoint policy; plaintext transport requires an explicit opt-in."""

from urllib.parse import urlsplit


def validate_api_url(value: str, *, allow_insecure_http: bool = False) -> str:
    endpoint = urlsplit(value)
    schemes = ("https", "http") if allow_insecure_http else ("https",)
    if (
        endpoint.scheme not in schemes
        or not endpoint.hostname
        or endpoint.username is not None
        or endpoint.password is not None
        or endpoint.query
        or endpoint.fragment
    ):
        protocol = "HTTP or HTTPS" if allow_insecure_http else "HTTPS"
        raise ValueError(f"Use an {protocol} API URL without credentials, query or fragment")
    # Accessing port also rejects malformed or out-of-range port numbers.
    _ = endpoint.port
    return value.rstrip("/")


def websocket_url(value: str) -> str:
    endpoint = urlsplit(validate_api_url(value, allow_insecure_http=True))
    return endpoint._replace(scheme="wss" if endpoint.scheme == "https" else "ws").geturl()
