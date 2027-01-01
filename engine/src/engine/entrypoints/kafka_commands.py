"""`rengine kafka run`: the Kafka channel worker (intake and reply delivery)."""

import typer

from engine.entrypoints.worker_commands import WorkerRunner, run_until_stopped


def create_kafka_app(run: WorkerRunner | None) -> typer.Typer:
    app = typer.Typer(no_args_is_help=True)

    @app.command("run")
    def run_channel() -> None:
        """Consume customer messages and deliver replies until stopped (Ctrl-C or SIGTERM)."""
        if run is None:
            typer.echo("kafka channel is not wired", err=True)
            raise typer.Exit(2)
        if run_until_stopped(run):
            typer.echo("kafka channel stopped")

    return app
