"""`rengine worker`: the `engine-worker` process (Procfile): timers, signal delivery, crash
recovery, unmatched-event expiry, with the conversation layer's listener, so background
outcomes (provider callbacks, timeouts, human releases) reach the customer's outbox."""

import asyncio
import os
import signal
from collections.abc import Callable, Coroutine
from typing import Any

import typer

type WorkerRunner = Callable[[], Coroutine[Any, Any, None]]


def run_until_stopped(run: WorkerRunner) -> bool:
    """Run a long-lived process until it ends or is told to stop; true when it was stopped.

    Ctrl-C and SIGTERM (`docker stop`, a deploy rollout) both cancel the run, so its `finally`
    blocks close the container and flush pending spans. A second SIGTERM while that cleanup
    is still running ends the process at once (the signal's default action), so a cleanup
    that hangs can always be stopped without waiting for SIGKILL. Windows event loops cannot
    watch SIGTERM; there only Ctrl-C stops the process cleanly."""
    try:
        return asyncio.run(_run_until_sigterm(run))
    except KeyboardInterrupt:
        return True


async def _run_until_sigterm(run: WorkerRunner) -> bool:
    loop = asyncio.get_running_loop()
    task = asyncio.ensure_future(run())
    stopped = False

    def stop() -> None:
        nonlocal stopped
        if stopped:
            # Asked twice: the cleanup is not finishing. It is not cancelled a second time
            # (that would leave it half done and still running); the process ends now.
            loop.remove_signal_handler(signal.SIGTERM)
            os.kill(os.getpid(), signal.SIGTERM)
            return
        stopped = True
        task.cancel()

    watching = False
    try:
        loop.add_signal_handler(signal.SIGTERM, stop)
        watching = True
    except (NotImplementedError, AttributeError, ValueError, RuntimeError):
        pass  # Windows, or not the main thread: SIGTERM keeps its default behaviour
    try:
        await task
    except asyncio.CancelledError:
        if not stopped:
            raise
    finally:
        if watching:
            loop.remove_signal_handler(signal.SIGTERM)
    return stopped


def create_worker_app(run: WorkerRunner | None) -> typer.Typer:
    app = typer.Typer()

    @app.callback(invoke_without_command=True)
    def worker() -> None:
        """Run the engine worker until stopped (Ctrl-C or SIGTERM)."""
        if run is None:
            typer.echo("worker is not wired", err=True)
            raise typer.Exit(2)
        if run_until_stopped(run):
            typer.echo("worker stopped")

    return app
