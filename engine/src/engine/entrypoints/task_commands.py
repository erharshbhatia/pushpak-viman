"""`rengine task …`: list, show, claim, note, and release human tasks (the agent console
is a separate surface). Thin: each command calls a `HumanTasks` use case and prints the result."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from typing import Annotated
from uuid import UUID

import typer

from engine.domain.human_task import HumanTask, ReleaseOutcome
from engine.domain.values import JsonValue
from engine.humans.tasks import HumanTasks, TaskRefused
from engine.humans.views import TaskView

type TaskServicesFactory = Callable[[], AbstractAsyncContextManager[HumanTasks]]


def create_task_app(services: TaskServicesFactory | None) -> typer.Typer:
    app = typer.Typer(no_args_is_help=True)

    def run[T](action: Callable[[HumanTasks], Awaitable[T]]) -> T:
        if services is None:
            typer.echo("Human tasks are not wired in this build.", err=True)
            raise typer.Exit(code=1)
        factory = services

        async def go() -> T:
            async with factory() as tasks:
                return await action(tasks)

        return asyncio.run(go())

    @app.command("list")
    def list_tasks(
        queue: Annotated[str | None, typer.Option(help="Only this queue.")] = None,
        limit: Annotated[int, typer.Option(min=1, max=500)] = 50,
    ) -> None:
        """Open and claimed tasks, soonest SLA first."""
        page = run(lambda tasks: tasks.list_open(queue=queue, limit=limit))
        if not page.items:
            typer.echo("No open tasks.")
        for task in page.items:
            typer.echo(_line(task))

    @app.command("show")
    def show(task_id: UUID) -> None:
        """A task with its handoff package, thread, tool history, and recent turns."""
        view = run(lambda tasks: tasks.show(task_id))
        _exit_if_refused(view)
        assert isinstance(view, TaskView)
        typer.echo(_line(view.task))
        if view.mood is not None:
            typer.echo(f"mood: {view.mood}")
        typer.echo(_json("package", dict(view.task.package)))
        typer.echo(_json("frames", list(view.frames)))
        typer.echo(_json("tool_calls", list(view.tool_calls)))
        typer.echo(_json("recent_turns", list(view.recent_turns)))
        for note in view.notes:
            typer.echo(f"[{note.created_at.isoformat()}] {note.author}: {note.body}")

    @app.command("claim")
    def claim(task_id: UUID, agent: Annotated[str, typer.Option(help="Who claims it.")]) -> None:
        """Claim a task for an agent."""
        result = run(lambda tasks: tasks.claim(task_id, agent=agent))
        _exit_if_refused(result)
        assert isinstance(result, HumanTask)
        typer.echo(_line(result))

    @app.command("note")
    def note(task_id: UUID, body: str, author: Annotated[str, typer.Option()] = "agent") -> None:
        """Add a note to a task's thread."""
        _exit_if_refused(run(lambda tasks: tasks.add_note(task_id, author=author, body=body)))
        typer.echo("Note added.")

    @app.command("release")
    def release(
        task_id: UUID,
        outcome: Annotated[str, typer.Argument(help="Outcome code, e.g. RESOLVED.")],
        notes: Annotated[str | None, typer.Option(help="Notes for the record.")] = None,
        agent: Annotated[str, typer.Option(help="Who releases it.")] = "agent",
    ) -> None:
        """Hand the case back: the traversal follows its HANDOFF node's `release` edge."""
        released = ReleaseOutcome(code=outcome, notes=notes, released_by=agent)
        result = run(lambda tasks: tasks.release(task_id, released))
        _exit_if_refused(result)
        assert isinstance(result, HumanTask)
        typer.echo(_line(result))

    return app


def _line(task: HumanTask) -> str:
    return (
        f"{task.task_id}  {task.status.value:<9} queue={task.queue} "
        f"sla_due={task.sla_due_at.isoformat()} reasons={','.join(task.reason_codes)} "
        f"traversal={task.traversal_id}" + (f" assignee={task.assignee}" if task.assignee else "")
    )


def _json(title: str, value: JsonValue) -> str:
    return f"{title}: {json.dumps(value, indent=2, sort_keys=True, default=str)}"


def _exit_if_refused(result: object) -> None:
    if isinstance(result, TaskRefused):
        typer.echo(f"Refused: {result.reason}", err=True)
        raise typer.Exit(code=1)
