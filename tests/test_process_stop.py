"""`rengine worker` and `rengine kafka run` stop cleanly on Ctrl-C and SIGTERM: the run is
cancelled, so its `finally` blocks close the container and flush pending spans."""

import asyncio
import os
import signal
import sys

import pytest
import typer
from typer.testing import CliRunner

from engine.entrypoints import worker_commands
from engine.entrypoints.kafka_commands import create_kafka_app
from engine.entrypoints.worker_commands import WorkerRunner, create_worker_app, run_until_stopped


def kafka_cli(run: WorkerRunner | None) -> typer.Typer:
    cli = typer.Typer()
    cli.add_typer(create_kafka_app(run), name="kafka")
    return cli


def test_a_run_that_ends_by_itself_was_not_stopped() -> None:
    ran: list[str] = []

    async def run() -> None:
        ran.append("done")

    assert run_until_stopped(run) is False
    assert ran == ["done"]


def test_a_failing_run_still_raises() -> None:
    async def run() -> None:
        raise RuntimeError("worker broke")

    with pytest.raises(RuntimeError, match="worker broke"):
        run_until_stopped(run)


def test_a_loop_that_cannot_watch_sigterm_still_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    # Windows: `add_signal_handler` is not implemented.
    def unsupported(*_args: object, **_kwargs: object) -> None:
        raise NotImplementedError

    monkeypatch.setattr(asyncio.BaseEventLoop, "add_signal_handler", unsupported, raising=False)
    monkeypatch.setattr(asyncio.SelectorEventLoop, "add_signal_handler", unsupported, raising=False)
    ran: list[str] = []

    async def run() -> None:
        ran.append("done")

    assert run_until_stopped(run) is False
    assert ran == ["done"]


def test_ctrl_c_runs_the_cleanup_and_counts_as_stopped() -> None:
    steps: list[str] = []

    async def run() -> None:
        try:
            signal.raise_signal(signal.SIGINT)
            await asyncio.sleep(30)
        finally:
            await asyncio.sleep(0)  # cleanup may still await, like `container.aclose()`
            steps.append("closed")

    assert run_until_stopped(run) is True
    assert steps == ["closed"]


def test_a_keyboard_interrupt_out_of_the_loop_counts_as_stopped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def interrupted(main: object) -> bool:
        main.close()  # type: ignore[attr-defined]
        raise KeyboardInterrupt

    monkeypatch.setattr(asyncio, "run", interrupted)

    async def run() -> None:
        return None

    assert run_until_stopped(run) is True


@pytest.mark.skipif(sys.platform == "win32", reason="Windows event loops cannot watch SIGTERM")
def test_sigterm_cancels_the_run_so_its_cleanup_runs() -> None:
    steps: list[str] = []

    async def run() -> None:
        try:
            os.kill(os.getpid(), signal.SIGTERM)
            await asyncio.sleep(30)
        finally:
            await asyncio.sleep(0)  # cleanup may still await, like `container.aclose()`
            steps.append("closed")

    assert run_until_stopped(run) is True
    assert steps == ["closed"]
    assert signal.getsignal(signal.SIGTERM) is signal.SIG_DFL


class _Signals:
    """Stands in for the loop's signal handlers, so the SIGTERM rules can be checked on any
    platform without sending the test process a real signal."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.handlers: dict[int, object] = {}
        self.removed: list[int] = []
        self.killed: list[tuple[int, int]] = []
        probe = asyncio.new_event_loop()
        probe.close()
        loop_class = type(probe)

        def add(_loop: object, sig: int, callback: object) -> None:
            self.handlers[sig] = callback

        def remove(_loop: object, sig: int) -> bool:
            self.removed.append(sig)
            return self.handlers.pop(sig, None) is not None

        monkeypatch.setattr(loop_class, "add_signal_handler", add, raising=False)
        monkeypatch.setattr(loop_class, "remove_signal_handler", remove, raising=False)
        monkeypatch.setattr(os, "kill", lambda pid, sig: self.killed.append((pid, sig)))

    def sigterm(self) -> None:
        self.handlers[signal.SIGTERM]()  # type: ignore[operator]


def test_one_sigterm_cancels_the_run_and_lets_its_cleanup_finish(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    signals = _Signals(monkeypatch)
    steps: list[str] = []

    async def run() -> None:
        try:
            signals.sigterm()
            await asyncio.sleep(30)
        finally:
            await asyncio.sleep(0)
            steps.append("closed")

    assert run_until_stopped(run) is True
    assert steps == ["closed"]
    assert signals.killed == []
    assert signals.removed == [signal.SIGTERM]


def test_a_second_sigterm_during_a_cleanup_that_hangs_ends_the_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    signals = _Signals(monkeypatch)
    steps: list[str] = []

    async def run() -> None:
        try:
            signals.sigterm()
            await asyncio.sleep(30)
        finally:
            await asyncio.sleep(0)  # the cleanup is under way when the second one arrives
            signals.sigterm()
            # The handler is gone and the signal re-sent: its default action ends the process.
            steps.append(f"handler removed: {signal.SIGTERM not in signals.handlers}")
            await asyncio.sleep(0)
            steps.append("cleanup was not cancelled a second time")

    assert run_until_stopped(run) is True
    assert steps == ["handler removed: True", "cleanup was not cancelled a second time"]
    assert signals.killed == [(os.getpid(), signal.SIGTERM)]


def test_the_commands_report_a_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    async def run() -> None:
        return None

    monkeypatch.setattr(worker_commands, "run_until_stopped", lambda _run: True)
    monkeypatch.setattr("engine.entrypoints.kafka_commands.run_until_stopped", lambda _run: True)

    worker = CliRunner().invoke(create_worker_app(run))
    kafka = CliRunner().invoke(kafka_cli(run), ["kafka", "run"])

    assert (worker.exit_code, worker.output.strip()) == (0, "worker stopped")
    assert (kafka.exit_code, kafka.output.strip()) == (0, "kafka channel stopped")


def test_an_unwired_command_exits_with_an_error() -> None:
    assert CliRunner().invoke(create_worker_app(None)).exit_code == 2
    assert CliRunner().invoke(kafka_cli(None), ["kafka", "run"]).exit_code == 2
