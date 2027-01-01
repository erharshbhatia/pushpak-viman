"""`rengine`: the command-line entrypoint, a thin registry of sub-apps.

Each command group is one module exposing `create_<group>_app(deps)` and one
line in `_GROUPS`. Commands parse arguments, call a use case or domain service, and format
the result; they never choose implementations (bootstrap passes them in `CliDependencies`).
Packages the engine must not import (the simulator) publish a `CommandGroup` factory under
the `rengine.commands` entry point group; bootstrap passes them in as `plugins`.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import typer

from engine.entrypoints.chat_commands import ChatSessionFactory, create_chat_app
from engine.entrypoints.graph_commands import GraphAdminFactory, create_graph_app
from engine.entrypoints.kafka_commands import create_kafka_app
from engine.entrypoints.task_commands import TaskServicesFactory, create_task_app
from engine.entrypoints.traversal_commands import ReportLoader, create_traversal_app
from engine.entrypoints.worker_commands import WorkerRunner, create_worker_app
from engine.graph.linter.context import ValidationEnv
from engine.graph.tools import TargetEnvironment

type GraphEnvFactory = Callable[[TargetEnvironment, Sequence[str]], ValidationEnv]
"""Builds a validation environment for a target, with extension hooks named `module:attr`."""


@dataclass(frozen=True, slots=True, kw_only=True)
class CliDependencies:
    graph_env: GraphEnvFactory
    graphs: GraphAdminFactory | None = None
    """`rengine graph import|export|list|activate|retire` (None: not wired)."""
    graph_target: Callable[[], TargetEnvironment] | None = None
    """The configured target (`RE_TOOLS__TARGET`) `graph import` validates for by default
    (None: `local`)."""
    chat: ChatSessionFactory | None = None
    """`rengine chat` (None: the command reports it is not wired)."""
    traversal: ReportLoader | None = None
    """`rengine traversal show`."""
    worker: WorkerRunner | None = None
    """`rengine worker` (the `engine-worker` process)."""
    kafka: WorkerRunner | None = None
    """`rengine kafka run` (the Kafka channel worker)."""
    tasks: TaskServicesFactory | None = None
    """`rengine task` (None: the group reports it is not wired)."""


type GroupFactory = Callable[[CliDependencies], typer.Typer]


@dataclass(frozen=True, slots=True, kw_only=True)
class CommandGroup:
    """A command group from another workspace package (e.g. the simulator's `sim`), which the
    engine cannot import; bootstrap discovers these through entry points."""

    name: str
    help: str
    app: typer.Typer


_GROUPS: list[tuple[str, str, GroupFactory]] = [
    (
        "graph",
        "Validate graph files; import, export, list, activate, and retire stored graphs.",
        lambda deps: create_graph_app(
            deps.graph_env, deps.graphs, configured_target=deps.graph_target
        ),
    ),
    ("chat", "Chat with the orchestrator in the terminal.", lambda d: create_chat_app(d.chat)),
    (
        "worker",
        "Run the engine worker (timers, signals, recovery).",
        lambda d: create_worker_app(d.worker),
    ),
    (
        "kafka",
        "Run the Kafka channel (customer messages in, replies out).",
        lambda d: create_kafka_app(d.kafka),
    ),
    (
        "traversal",
        "Inspect traversals (visit timeline, tool calls, decisions).",
        lambda d: create_traversal_app(d.traversal),
    ),
    (
        "task",
        "List, show, claim, note, and release human tasks.",
        lambda d: create_task_app(d.tasks),
    ),
]


def create_app(deps: CliDependencies, plugins: Sequence[CommandGroup] = ()) -> typer.Typer:
    app = typer.Typer(name="rengine", help="Pushpak Viman engine tools.", no_args_is_help=True)
    for name, help_text, factory in _GROUPS:
        app.add_typer(factory(deps), name=name, help=help_text)
    for plugin in plugins:
        app.add_typer(plugin.app, name=plugin.name, help=plugin.help)
    return app
