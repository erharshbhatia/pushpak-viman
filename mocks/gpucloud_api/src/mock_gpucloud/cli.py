"""`rengine mock …`: drive a running mock from the terminal.

`rengine mock scenario overheating` loads a fixture; `rengine mock finish op-000001` ends a
restart, which sends the signed callback to the engine. The engine finds the group through
the `rengine.commands` entry point and never imports the mock.
"""

from typing import Annotated, Literal

import httpx
import typer

from engine.entrypoints.cli import CommandGroup
from mock_gpucloud.config import MockSettings

TIMEOUT_S = 30.0


def create_mock_app(
    *, base_url: str | None = None, transport: httpx.BaseTransport | None = None
) -> typer.Typer:
    app = typer.Typer(no_args_is_help=True)

    def call(method: str, path: str, body: dict[str, object] | None = None) -> httpx.Response:
        url = base_url or MockSettings().public_url
        with httpx.Client(base_url=url, timeout=TIMEOUT_S, transport=transport) as client:
            try:
                reply = client.request(method, f"/_control{path}", json=body)
            except httpx.TransportError as error:
                typer.echo(f"no mock at {url}: {type(error).__name__}", err=True)
                raise typer.Exit(code=1) from error
        if reply.is_error:
            typer.echo(f"the mock refused ({reply.status_code}): {reply.text}", err=True)
            raise typer.Exit(code=1)
        return reply

    @app.command("scenario")
    def scenario(
        ids: Annotated[
            list[str] | None, typer.Argument(help="Fixtures to load; none: list them.")
        ] = None,
    ) -> None:
        """Load fixtures (everything created before is dropped), or list them."""
        reply = call("POST", "/scenario", {"ids": ids}) if ids else call("GET", "/scenario")
        info = reply.json()
        for fixture in info["fixtures"]:
            mark = "*" if fixture["id"] in info["loaded"] else " "
            typer.echo(f"{mark} {fixture['id']}: {fixture['summary']}")

    @app.command("customers")
    def customers() -> None:
        """List the loaded customers and the phone number each chats from."""
        for row in call("GET", "/customers").json():
            typer.echo(f"{row['phone']}  {row['account_id']}  {row['company']} ({row['fixture']})")

    @app.command("finish")
    def finish(
        operation_id: Annotated[str, typer.Argument(help="The operation, e.g. op-000001.")],
        status: Annotated[
            Literal["SUCCEEDED", "FAILED"], typer.Argument(help="How it ends.")
        ] = "SUCCEEDED",
        detail: Annotated[str | None, typer.Option(help="Why it failed.")] = None,
        copies: Annotated[int, typer.Option(min=1, max=5, help="Send it this many times.")] = 1,
    ) -> None:
        """End an instance operation and send its signed callback to the engine."""
        body: dict[str, object] = {"status": status, "detail": detail, "copies": copies}
        for delivery in call("POST", f"/operation/{operation_id}", body).json():
            result = delivery["status_code"] or delivery["error"]
            typer.echo(f"{delivery['source']} {delivery['event_id']} -> {result}")

    return app


def create_mock_group() -> CommandGroup:
    """Entry point `rengine.commands: mock`."""
    return CommandGroup(
        name="mock", help="Drive the local mock support API.", app=create_mock_app()
    )
