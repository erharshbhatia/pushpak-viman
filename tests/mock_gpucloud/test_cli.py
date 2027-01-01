"""`rengine mock …` against the control API."""

import json

import httpx
from typer.testing import CliRunner

from mock_gpucloud.cli import create_mock_app


def test_finish_reports_each_delivery() -> None:
    seen: list[tuple[str, object]] = []

    def control(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, json.loads(request.content)))
        row = {
            "source": "instance_operation",
            "event_id": "evt-1",
            "operation_id": "op-000001",
            "status_code": 200,
            "error": None,
        }
        return httpx.Response(200, json=[row])

    app = create_mock_app(base_url="http://mock", transport=httpx.MockTransport(control))
    result = CliRunner().invoke(app, ["finish", "op-000001", "FAILED", "--detail", "Host down"])
    assert result.exit_code == 0, result.output
    assert "instance_operation evt-1 -> 200" in result.output
    assert seen == [
        (
            "/_control/operation/op-000001",
            {"status": "FAILED", "detail": "Host down", "copies": 1},
        )
    ]


def test_a_refusal_and_a_missing_mock_exit_with_an_error() -> None:
    def refuse(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"detail": "no fixture"})

    def absent(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    for handler, words in ((refuse, "refused (404)"), (absent, "no mock at http://mock")):
        app = create_mock_app(base_url="http://mock", transport=httpx.MockTransport(handler))
        result = CliRunner().invoke(app, ["scenario", "nope"])
        assert result.exit_code == 1
        assert words in result.output
