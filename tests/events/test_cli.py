"""`rengine task …` through Typer's runner."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from typer.testing import CliRunner

from engine.domain.outcome import Handoff
from engine.entrypoints.task_commands import create_task_app
from engine.humans.tasks import HumanTasks
from tests.events.support import GRAPHS, event_env
from tests.runtime.conftest import HarnessFactory

runner = CliRunner()


async def test_task_commands_list_show_and_release(make_harness: HarnessFactory) -> None:
    async with make_harness(graphs_dir=GRAPHS) as harness:
        tasks = event_env(harness).tasks
        started = await harness.start("handoff_flow@1")
        assert isinstance(started.outcome, Handoff)
        task_id = started.outcome.human_task_id

        @asynccontextmanager
        async def services() -> AsyncIterator[HumanTasks]:
            yield tasks

        app = create_task_app(services)
        # Typer runs each command with asyncio.run, so drive it from a worker thread.
        import asyncio

        listed = await asyncio.to_thread(runner.invoke, app, ["list"])
        assert listed.exit_code == 0, listed.output
        assert str(task_id) in listed.output
        shown = await asyncio.to_thread(runner.invoke, app, ["show", str(task_id)])
        assert shown.exit_code == 0, shown.output
        assert "Customer asks about a refund." in shown.output
        released = await asyncio.to_thread(
            runner.invoke, app, ["release", str(task_id), "RESOLVED", "--notes", "done"]
        )
        assert released.exit_code == 0, released.output
        assert "RELEASED" in released.output
        refused = await asyncio.to_thread(runner.invoke, app, ["release", str(task_id), "X"])
        assert refused.exit_code == 1


def test_task_commands_without_services_report_it() -> None:
    result = runner.invoke(create_task_app(None), ["list"])
    assert result.exit_code == 1
