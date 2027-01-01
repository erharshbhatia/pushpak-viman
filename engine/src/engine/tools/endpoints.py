"""Endpoint origins: the part of a provider URL that is safe to show.

A configured base URL may carry credentials (`https://user:token@host`), a secret path
segment, a query string (`?key=...`) or a fragment. The builder's Connections page shows only
the origin, `scheme://host[:port]`, so none of those can leave the server.
"""

from urllib.parse import urlsplit

_SCHEMES = frozenset({"http", "https"})


def endpoint_origin(url: str | None) -> str | None:
    """`scheme://host[:port]` of an http(s) `url`; None when it is not one."""
    if not url:
        return None
    try:
        parts = urlsplit(url.strip())
        host = parts.hostname
        port = parts.port
    except ValueError:
        return None
    if parts.scheme.lower() not in _SCHEMES or not host:
        return None
    shown = f"[{host}]" if ":" in host else host
    return f"{parts.scheme.lower()}://{shown}" + (f":{port}" if port is not None else "")
