"""The local-only rule of APIs served without authentication (the builder and the web chat).

"Local only" has to hold against two kinds of caller: another machine, and a web page in
the developer's own browser (which runs on this machine, so its requests come from a
loopback peer). The layers:
- at startup, the configured bind host (`RE_BUILDER__BIND_HOST`, which must match
  `uvicorn --host`) must be a loopback address, or the API is not mounted at all;
- per request (`LocalOnlyPolicy.refusal`): the peer and the socket the request arrived on
  are loopback IP addresses; no forwarding header is present (a direct local client never
  sends one, a proxy or tunnel does); the `Host` header names this machine (a DNS-rebinding
  page sends its own domain);
- per mutating request (`LocalOnlyPolicy.cross_site_refusal`): the browser's `Origin` and
  `Sec-Fetch-Site` show a loopback or configured origin, and the client sent
  `X-Builder-Client` (a custom header forces a CORS preflight, which only a configured
  origin passes), with a JSON body (so an HTML form cannot submit one).

The web chat (`/v1/chat`) takes the same rule with two differences: its reads are checked for
the page they come from as well, because they return a customer's conversation, and its page
does not send `X-Builder-Client`; the JSON body alone already forces the preflight.

One reverse proxy may be trusted (`RE_BUILDER__TRUSTED_PROXY`, off by default):
the builder UI's nginx in the docker compose stack, whose connections never come from a
loopback peer. A request whose peer is in that network is judged on the original client
instead: the proxy names it in exactly one `X-Builder-Peer` header, which must be a
loopback IP or one of `RE_BUILDER__TRUSTED_PROXY_CLIENTS` (the address the host's own
connections arrive from through a port published on 127.0.0.1); every other check (no
other forwarding header, a loopback `Host`, and the cross-site checks) stays the same.
From any other peer `X-Builder-Peer` is a forwarding header like the rest and is refused.
"""

import ipaddress
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from urllib.parse import urlsplit

LOCALHOST_NAMES = frozenset({"localhost", "localhost.localdomain"})
LOCAL_HOST_HEADERS = frozenset({"127.0.0.1", "localhost", "::1"})
"""`Host` values (port stripped) a local client sends; `RE_BUILDER__ALLOWED_HOSTS` adds more."""
PEER_HEADER = "x-builder-peer"
"""The original client's IP, set by the trusted proxy only."""
FORWARDING_HEADERS = ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-real-ip", PEER_HEADER)
CLIENT_HEADER = "X-Builder-Client"
"""Required on every mutating builder request (any non-empty value, e.g. `canvas`)."""
MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
BODY_METHODS = frozenset({"POST", "PUT", "PATCH"})
"""Mutations that carry a body and so must declare `Content-Type: application/json`. A
DELETE is never a CORS-simple request, so a browser always preflights it."""
JSON_MEDIA_TYPE = "application/json"
DEFAULT_MAX_BODY_BYTES = 2 * 1024 * 1024
CROSS_SITE_FETCHES = frozenset({"cross-site", "same-site"})


def is_loopback(host: str | None) -> bool:
    """True for `localhost` and any loopback IP (127.0.0.0/8, ::1, IPv4-mapped loopback).
    For configured names (the bind host); a request's peer must be an IP (`is_loopback_ip`)."""
    if host is None:
        return False
    text = host.strip().strip("[]").lower()
    return text in LOCALHOST_NAMES or is_loopback_ip(text)


def is_loopback_ip(host: str | None) -> bool:
    """True only for a loopback IP literal (brackets allowed); names are never trusted."""
    address = ip_literal(host)
    return address is not None and address.is_loopback


def is_private_ip(host: str | None) -> bool:
    """True for an IP literal that is not globally routable, unspecified (`0.0.0.0`, `::`) or
    multicast: a bind host a trusted proxy may reach on a private network."""
    address = ip_literal(host)
    return address is not None and not (
        address.is_global or address.is_unspecified or address.is_multicast
    )


IpAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IpNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


def ip_literal(host: str | None) -> IpAddress | None:
    """The IP `host` names (brackets allowed, IPv4-mapped IPv6 unwrapped), or None for a name
    or anything else that is not an IP literal."""
    if host is None:
        return None
    try:
        address = ipaddress.ip_address(host.strip().strip("[]"))
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def host_header_name(value: str) -> str:
    """The host of a `Host` header, lowercased, without port or IPv6 brackets."""
    text = value.strip().lower()
    if text.startswith("["):
        end = text.find("]")
        return text[1:end] if end > 0 else text
    if text.count(":") == 1:
        return text.split(":", 1)[0]
    return text


def is_loopback_origin(origin: str) -> bool:
    """`http(s)://127.0.0.1|localhost|[::1][:port]`, nothing else (no path, no `null`)."""
    try:
        parts = urlsplit(origin)
        port = parts.port
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or parts.path or parts.query or parts.fragment:
        return False
    if parts.username is not None or parts.password is not None:
        return False
    host = parts.hostname
    if host is None or host not in LOCAL_HOST_HEADERS:
        return False
    return port is None or 0 < port < 65536


def is_json(content_type: str | None) -> bool:
    """`application/json`, with or without parameters (`; charset=utf-8`)."""
    if content_type is None:
        return False
    return content_type.split(";", 1)[0].strip().lower() == JSON_MEDIA_TYPE


@dataclass(frozen=True, slots=True, kw_only=True)
class LocalOnlyPolicy:
    """Who may call an unauthenticated local API. Headers are read lowercased."""

    api: str = "builder"
    """The API's name in a refusal."""
    needs_client_header: bool = True
    """Whether a mutation must carry `X-Builder-Client`."""
    guards_reads: bool = False
    """Whether a read from another site's page is refused too."""
    allowed_hosts: frozenset[str] = field(default_factory=frozenset)
    """Extra loopback names a `Host` header may carry (`RE_BUILDER__ALLOWED_HOSTS`)."""
    allowed_origins: frozenset[str] = field(default_factory=frozenset)
    """Browser origins allowed cross-origin (`RE_BUILDER__CORS_ORIGINS`, loopback only)."""
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES
    trusted_proxy: IpNetwork | None = None
    """The one reverse proxy whose requests are judged on `X-Builder-Peer`
    (`RE_BUILDER__TRUSTED_PROXY`); None: no proxy is trusted."""
    trusted_clients: frozenset[IpAddress] = field(default_factory=frozenset)
    """Original clients the trusted proxy may name besides loopback IPs
    (`RE_BUILDER__TRUSTED_PROXY_CLIENTS`)."""

    @classmethod
    def of(
        cls,
        *,
        api: str = "builder",
        needs_client_header: bool = True,
        guards_reads: bool = False,
        allowed_hosts: Iterable[str] = (),
        allowed_origins: Iterable[str] = (),
        max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
        trusted_proxy: str | None = None,
        trusted_clients: Iterable[str] = (),
    ) -> "LocalOnlyPolicy":
        clients = (ip_literal(c) for c in trusted_clients)
        return cls(
            api=api,
            needs_client_header=needs_client_header,
            guards_reads=guards_reads,
            allowed_hosts=frozenset(host_header_name(h) for h in allowed_hosts),
            allowed_origins=frozenset(o.rstrip("/").lower() for o in allowed_origins),
            max_body_bytes=max_body_bytes,
            trusted_proxy=None if trusted_proxy is None else ipaddress.ip_network(trusted_proxy),
            trusted_clients=frozenset(c for c in clients if c is not None),
        )

    def refusal(
        self,
        *,
        peer: str | None,
        server: str | None,
        headers: Mapping[str, str],
        peer_header_values: Sequence[str] | None = None,
    ) -> str | None:
        """Why a request is not from this machine (403 `NOT_LOCAL`), or None.
        `peer_header_values` are every `X-Builder-Peer` value the request carried (a mapping
        shows one); None reads the one in `headers`."""
        if self.is_trusted_proxy(peer):
            values = (
                list(peer_header_values)
                if peer_header_values is not None
                else [headers[PEER_HEADER]]
                if PEER_HEADER in headers
                else []
            )
            return self._proxied_refusal(values, headers)
        if not is_loopback_ip(peer):
            return f"the {self.api} API answers only requests from this machine"
        if not is_loopback_ip(server):
            return f"the {self.api} API answers only on a loopback address"
        return self._forwarding_or_host_refusal(headers, FORWARDING_HEADERS)

    def is_trusted_proxy(self, peer: str | None) -> bool:
        address = ip_literal(peer)
        return (
            self.trusted_proxy is not None
            and address is not None
            and address.version == self.trusted_proxy.version
            and address in self.trusted_proxy
        )

    def _proxied_refusal(self, values: Sequence[str], headers: Mapping[str, str]) -> str | None:
        """The trusted proxy's request: the socket is the proxy-facing interface (the bind host
        was checked at startup), so the original client named in `X-Builder-Peer` stands in for
        the peer; nothing else is relaxed."""
        if len(values) != 1:
            return "the trusted proxy must name exactly one original client (X-Builder-Peer)"
        client = ip_literal(values[0])
        if client is None or not (client.is_loopback or client in self.trusted_clients):
            return f"the {self.api} API answers only requests from this machine"
        others = tuple(name for name in FORWARDING_HEADERS if name != PEER_HEADER)
        return self._forwarding_or_host_refusal(headers, others)

    def _forwarding_or_host_refusal(
        self, headers: Mapping[str, str], forwarding: Iterable[str]
    ) -> str | None:
        forwarded = next((name for name in forwarding if name in headers), None)
        if forwarded is not None:
            return f"the {self.api} API does not answer forwarded requests ({forwarded})"
        host = headers.get("host")
        if host is None or host_header_name(host) not in LOCAL_HOST_HEADERS | self.allowed_hosts:
            return f"the {self.api} API answers only requests addressed to localhost or 127.0.0.1"
        return None

    def cross_site_refusal(self, *, method: str, headers: Mapping[str, str]) -> str | None:
        """Why a request may come from a page it must not (403 `CROSS_SITE`): a mutation, and
        with `guards_reads` any request."""
        mutates = method.upper() in MUTATING_METHODS
        if not (mutates or self.guards_reads):
            return None
        origin = headers.get("origin")
        allowed = origin is not None and origin.rstrip("/").lower() in self.allowed_origins
        if origin is not None and not (allowed or is_loopback_origin(origin)):
            return f"origin {origin!r} may not use the {self.api} API"
        if headers.get("sec-fetch-site", "").lower() in CROSS_SITE_FETCHES and not allowed:
            return f"a cross-site page may not use the {self.api} API"
        if (
            mutates
            and self.needs_client_header
            and not headers.get(CLIENT_HEADER.lower(), "").strip()
        ):
            return f"a builder change needs the {CLIENT_HEADER} header"
        return None

    def needs_json(self, method: str) -> bool:
        return method.upper() in BODY_METHODS
