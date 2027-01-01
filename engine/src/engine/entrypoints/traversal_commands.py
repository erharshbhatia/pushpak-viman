"""`rengine traversal show <id>`: the visit timeline, tool calls, decisions, and model calls
of a traversal, from the audit tables. Read-only."""

import asyncio
from collections.abc import Callable, Coroutine
from typing import Annotated, Any
from uuid import UUID

import typer

from engine.application.traversal_report import TraversalReport
from engine.domain.traversal import TraversalId

type ReportLoader = Callable[[TraversalId], Coroutine[Any, Any, TraversalReport | None]]


def create_traversal_app(load: ReportLoader | None) -> typer.Typer:
    app = typer.Typer(no_args_is_help=True)

    @app.command("show")
    def show(traversal_id: Annotated[str, typer.Argument(help="Traversal id (UUID).")]) -> None:
        """Print a traversal's timeline from the audit tables."""
        if load is None:
            typer.echo("traversal show is not wired", err=True)
            raise typer.Exit(2)
        try:
            parsed = TraversalId(UUID(traversal_id))
        except ValueError:
            typer.echo(f"not a traversal id: {traversal_id}", err=True)
            raise typer.Exit(2) from None
        report = asyncio.run(load(parsed))
        if report is None:
            typer.echo(f"no traversal {traversal_id}", err=True)
            raise typer.Exit(1)
        typer.echo(render_report(report))

    return app


def render_report(report: TraversalReport) -> str:
    t = report.traversal
    lines = [
        f"traversal {t.id}  {t.graph_id}@{t.graph_version}  {t.status.value}"
        + (f"  outcome={t.outcome}" if t.outcome else ""),
        f"  case {t.case_id}  created {t.created_at:%Y-%m-%d %H:%M:%S}  version {t.version}",
        f"  cursor {' > '.join(f'{f.graph_id}:{f.cursor}' for f in t.frames)}",
        "",
        "visits:",
    ]
    for v in report.visits:
        edge = f" --{v.edge_label}--> {v.to_node_id}" if v.edge_label else ""
        indent = "  " * v.frame_depth
        title = report.title_of(v)
        named = f' "{title}"' if title else ""
        lines.append(
            f"  {v.visit_seq:>3} {v.started_at:%H:%M:%S} {indent}{v.graph_id}:{v.node_id}{named}"
            f" [{v.node_type}] {v.status.value}{edge}"
        )
    lines += ["", "tool calls:"]
    for c in report.tool_calls:
        reason = f" {c.error_category}" if c.error_category else ""
        lines.append(
            f"  visit {c.visit_seq:>3} {c.node_id}: {c.operation} ({c.op_class.value})"
            f" {c.status.value}{reason} attempts={c.attempts}"
        )
    lines += ["", "decisions:"]
    for d in report.decisions:
        rule = d.matched_rule if d.matched_rule is not None else "on_unknown"
        codes = f" reasons={','.join(d.reason_codes)}" if d.reason_codes else ""
        lines.append(f"  visit {d.visit_seq:>3} {d.node_id}: {d.policy_id} → {rule}{codes}")
    lines += ["", "model calls:"]
    for m in report.model_calls:
        lines.append(
            f"  visit {m.visit_seq if m.visit_seq is not None else '-':>3} {m.purpose.value}"
            f" {m.model} {m.latency_ms} ms stop={m.stop_reason}"
        )
    return "\n".join(lines)
