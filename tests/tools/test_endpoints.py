"""`endpoint_origin`: only `scheme://host[:port]` of a provider URL is ever shown."""

import pytest

from engine.tools.endpoints import endpoint_origin


@pytest.mark.parametrize(
    ("url", "origin"),
    [
        ("http://127.0.0.1:8081", "http://127.0.0.1:8081"),
        ("https://api.example.com/", "https://api.example.com"),
        ("HTTPS://API.Example.com:443/v1/secret-path", "https://api.example.com:443"),
        ("https://user:pass@api.example.com:8443/x?token=t#frag", "https://api.example.com:8443"),
        ("http://[::1]:9000/p", "http://[::1]:9000"),
        ("  http://host.test  ", "http://host.test"),
    ],
)
def test_keeps_only_the_origin(url: str, origin: str) -> None:
    assert endpoint_origin(url) == origin


@pytest.mark.parametrize(
    "url",
    [None, "", "not a url", "ftp://host/file", "file:///etc/passwd", "http://", "http://h:99999"],
)
def test_anything_else_is_none(url: str | None) -> None:
    assert endpoint_origin(url) is None
