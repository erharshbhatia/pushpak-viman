"""The builder API behind its one trusted reverse proxy (security-sensitive): the
docker compose stack's nginx, whose connections never come from a loopback peer. Off by
default; when configured, the proxy's requests are judged on the client it names in exactly
one `X-Builder-Peer` header, nothing else is relaxed, and nobody but the proxy can use that
header (spoofing from any other peer is refused)."""

from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from engine.bootstrap import BuilderNotLocal, require_local_builder
from engine.entrypoints.api.app import create_api_app
from engine.entrypoints.api.builder import LocalOnlyPolicy, create_builder_router
from engine.entrypoints.api.local_only import is_private_ip
from engine.settings import BuilderSettings
from tests.builder.api.conftest import CLIENT_HEADERS, PREFIX, BuilderApi, assert_problem
from tests.conftest import make_settings

PROXY = "10.237.41.10"
"""The nginx container's address (compose `ipv4_address`)."""
GATEWAY = "10.237.41.1"
"""The network gateway: where the host's connections to the 127.0.0.1-published port arrive from."""
ENGINE = "http://10.237.41.20:8080"
"""engine-api's private bind address: the socket the proxy's requests arrive on."""
UI_ORIGIN = "http://127.0.0.1:8088"
"""The page as the browser loads it, through the port published on 127.0.0.1."""
GRAPHS = f"{PREFIX}/graphs"
POLICY = LocalOnlyPolicy.of(trusted_proxy=f"{PROXY}/32", trusted_clients=[GATEWAY])
BROWSER = {"Host": "127.0.0.1:8088", "X-Builder-Peer": GATEWAY}
"""What nginx sends for a browser on this machine: its `Host`, and its peer as nginx saw it."""


def _from(
    api: BuilderApi, peer: str, policy: LocalOnlyPolicy | None = POLICY, base_url: str = ENGINE
) -> Any:
    app = create_api_app([create_builder_router(api.services, policy)])
    transport = httpx.ASGITransport(app=app, client=(peer, 40000))
    return httpx.AsyncClient(transport=transport, base_url=base_url)


# --- the proxy's own requests --------------------------------------------------------------------


async def test_the_proxy_is_judged_on_the_client_it_names(api: BuilderApi) -> None:
    async with _from(api, PROXY) as proxy:
        gateway = await proxy.get(GRAPHS, headers=BROWSER)
        loopback = await proxy.get(GRAPHS, headers={**BROWSER, "X-Builder-Peer": "127.0.0.1"})
        mapped = await proxy.get(GRAPHS, headers={**BROWSER, "X-Builder-Peer": "::ffff:127.0.0.1"})
        lan = await proxy.get(GRAPHS, headers={**BROWSER, "X-Builder-Peer": "192.168.1.7"})
        public = await proxy.get(GRAPHS, headers={**BROWSER, "X-Builder-Peer": "203.0.113.5"})
        named = await proxy.get(GRAPHS, headers={**BROWSER, "X-Builder-Peer": "localhost"})
        listed = await proxy.get(
            GRAPHS, headers={**BROWSER, "X-Builder-Peer": f"127.0.0.1, {GATEWAY}"}
        )

    assert [gateway.status_code, loopback.status_code, mapped.status_code] == [200, 200, 200]
    for refused in (lan, public, named, listed):
        assert_problem(refused, 403, "NOT_LOCAL")


async def test_the_proxy_must_name_exactly_one_client(api: BuilderApi) -> None:
    async with _from(api, PROXY) as proxy:
        missing = await proxy.get(GRAPHS, headers={"Host": "127.0.0.1:8088"})
        empty = await proxy.get(GRAPHS, headers={**BROWSER, "X-Builder-Peer": ""})
        twice = await proxy.get(
            GRAPHS,
            headers=[
                ("Host", "127.0.0.1:8088"),
                ("X-Builder-Peer", "127.0.0.1"),
                ("X-Builder-Peer", "127.0.0.1"),
            ],
        )

    for refused in (missing, empty, twice):
        assert_problem(refused, 403, "NOT_LOCAL")


@pytest.mark.parametrize(
    "header",
    [
        {"X-Forwarded-For": "127.0.0.1"},
        {"Forwarded": "for=127.0.0.1"},
        {"X-Real-IP": "127.0.0.1"},
        {"X-Forwarded-Host": "localhost"},
    ],
)
async def test_the_proxy_still_may_not_forward_other_headers(
    api: BuilderApi, header: dict[str, str]
) -> None:
    async with _from(api, PROXY) as proxy:
        response = await proxy.get(GRAPHS, headers={**BROWSER, **header})

    assert_problem(response, 403, "NOT_LOCAL")


async def test_the_host_and_cross_site_checks_are_unchanged_behind_the_proxy(
    api: BuilderApi,
) -> None:
    draft = {"graph_id": "toy_survey", "kind": "ROOT", "from_version": 1}
    same_origin = {**BROWSER, "Origin": UI_ORIGIN, "Sec-Fetch-Site": "same-origin"}
    async with _from(api, PROXY) as proxy:
        rebound = await proxy.get(GRAPHS, headers={**BROWSER, "Host": "attacker.example:8088"})
        no_host_port = await proxy.get(GRAPHS, headers={**BROWSER, "Host": "10.237.41.20:8080"})
        forged = await proxy.post(
            f"{PREFIX}/drafts",
            json=draft,
            headers={**BROWSER, **CLIENT_HEADERS, "Origin": "https://evil.example"},
        )
        cross_site = await proxy.post(
            f"{PREFIX}/drafts",
            json=draft,
            headers={**BROWSER, **CLIENT_HEADERS, "Sec-Fetch-Site": "cross-site"},
        )
        no_client_header = await proxy.post(f"{PREFIX}/drafts", json=draft, headers=same_origin)
        form = await proxy.post(
            f"{PREFIX}/drafts",
            content=b"graph_id=toy_survey",
            headers={**same_origin, **CLIENT_HEADERS, "Content-Type": "text/plain"},
        )
        created = await proxy.post(
            f"{PREFIX}/drafts", json=draft, headers={**same_origin, **CLIENT_HEADERS}
        )

    assert_problem(rebound, 403, "NOT_LOCAL")
    assert_problem(no_host_port, 403, "NOT_LOCAL")
    assert_problem(forged, 403, "CROSS_SITE")
    assert_problem(cross_site, 403, "CROSS_SITE")
    assert_problem(no_client_header, 403, "CROSS_SITE")
    assert_problem(form, 415, "UNSUPPORTED_MEDIA_TYPE")
    assert created.status_code == 201, created.text


# --- spoofing from anyone but the proxy ----------------------------------------------------------


@pytest.mark.parametrize(
    "peer",
    [
        GATEWAY,  # the host itself, straight to engine-api's private address
        "10.237.41.11",  # another container on the same network
        "10.237.41.30",  # e.g. the worker or the mock API
        "192.168.1.7",  # a LAN machine
        "203.0.113.5",  # the internet
    ],
)
async def test_nobody_but_the_proxy_can_name_a_client(api: BuilderApi, peer: str) -> None:
    async with _from(api, peer) as client:
        spoofed = await client.get(GRAPHS, headers={**BROWSER, "X-Builder-Peer": "127.0.0.1"})
        bare = await client.get(GRAPHS, headers={"Host": "127.0.0.1:8088"})

    assert_problem(spoofed, 403, "NOT_LOCAL")
    assert_problem(bare, 403, "NOT_LOCAL")


async def test_a_loopback_client_may_not_send_the_proxy_header(api: BuilderApi) -> None:
    for policy in (POLICY, None):
        async with _from(api, "127.0.0.1", policy, base_url="http://127.0.0.1:8080") as local:
            direct = await local.get(GRAPHS)
            spoofed = await local.get(GRAPHS, headers={"X-Builder-Peer": "127.0.0.1"})

        assert direct.status_code == 200
        assert_problem(spoofed, 403, "NOT_LOCAL")


async def test_off_by_default_the_proxy_is_just_another_foreign_peer(api: BuilderApi) -> None:
    async with _from(api, PROXY, policy=None) as proxy:
        response = await proxy.get(GRAPHS, headers=BROWSER)

    assert_problem(response, 403, "NOT_LOCAL")
    assert not LocalOnlyPolicy().is_trusted_proxy(PROXY)
    assert BuilderSettings().trusted_proxy is None


def test_only_peers_inside_the_trusted_network_are_the_proxy() -> None:
    policy = LocalOnlyPolicy.of(trusted_proxy="10.237.41.8/30")
    assert all(policy.is_trusted_proxy(p) for p in ("10.237.41.8", "10.237.41.11"))
    assert not any(
        policy.is_trusted_proxy(p)
        for p in ("10.237.41.12", "10.237.41.7", "127.0.0.1", "proxy", "", None, "fd00::1")
    )


# --- settings and startup ------------------------------------------------------------------------


def test_settings_accept_only_a_narrow_private_proxy_and_private_clients() -> None:
    accepted = BuilderSettings(
        trusted_proxy="10.237.41.10", trusted_proxy_clients=["10.237.41.1", "127.0.0.1"]
    )
    assert accepted.trusted_proxy == "10.237.41.10/32"
    assert BuilderSettings(trusted_proxy="192.168.4.0/24").trusted_proxy == "192.168.4.0/24"
    assert BuilderSettings(trusted_proxy="fd00::/120").trusted_proxy == "fd00::/120"

    for proxy in ("0.0.0.0/0", "::/0", "8.8.8.8", "10.0.0.0/16", "builder-ui", "0.0.0.0"):
        with pytest.raises(ValidationError, match="trusted proxy"):
            BuilderSettings(trusted_proxy=proxy)
    for client in ("8.8.4.4", "0.0.0.0", "gateway", "10.0.0.0/24"):
        with pytest.raises(ValidationError, match="trusted proxy client"):
            BuilderSettings(trusted_proxy=PROXY, trusted_proxy_clients=[client])
    with pytest.raises(ValidationError, match="needs RE_BUILDER__TRUSTED_PROXY"):
        BuilderSettings(trusted_proxy_clients=[GATEWAY])


def _startup(**builder: object) -> None:
    settings = make_settings().model_copy(
        update={"builder": BuilderSettings.model_validate({"enabled": True, **builder})}
    )
    require_local_builder(settings)


def test_startup_allows_a_private_bind_host_only_behind_a_trusted_proxy() -> None:
    _startup(bind_host="10.237.41.20", trusted_proxy=PROXY)
    _startup(bind_host="127.0.0.1", trusted_proxy=PROXY)
    for host in ("0.0.0.0", "::", "8.8.4.4", "engine-api"):
        with pytest.raises(BuilderNotLocal, match="not a loopback address"):
            _startup(bind_host=host, trusted_proxy=PROXY)
    with pytest.raises(BuilderNotLocal, match="not a loopback address"):
        _startup(bind_host="10.237.41.20")
    assert is_private_ip("10.237.41.20")
    assert not any(is_private_ip(h) for h in ("0.0.0.0", "::", "8.8.8.8", "224.0.0.1", "x"))
