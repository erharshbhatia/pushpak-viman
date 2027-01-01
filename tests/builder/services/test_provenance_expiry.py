from pathlib import Path

import pytest

from engine.application.builder.generation import GenerationWorld, ScenarioSynthesizer
from engine.application.builder.ports import ScenarioStatus
from engine.domain.coverage import CoverageCriterion
from engine.entrypoints.graph_commands import load_coverage_world
from engine.graph.analysis.paths import enumerate_paths
from engine.graph.linter.context import ValidationEnv
from simulator.explore import local_check


@pytest.mark.parametrize("changes_subject", [False, True])
async def test_repeated_read_after_expiry_in_a_subgraph(
    env: ValidationEnv, tmp_path: Path, changes_subject: bool
) -> None:
    child = tmp_path / "expiry_prompt"
    child.mkdir()
    (child / "graph.yaml").write_text(
        """
graph: {id: expiry_prompt, version: 1, kind: SUBGRAPH, title: Expiring prompt,
        description: Ask a question until it expires, owner: tests}
interface: {outcomes: [RETURNED]}
responses:
  question: {mode: TEMPLATE, text: {en: {default: "Continue?"}}}
entry: ask
nodes:
  ask: {type: CONFIRM, prompt: question, prompt_ttl: 1s, edges: {yes: finish, no: finish}}
  finish: {type: COMPLETE, outcome: RETURNED}
""",
        encoding="utf-8",
    )
    graph = tmp_path / "graph.yaml"
    graph.write_text(
        """
graph: {id: expiry_counter, version: 1, kind: ROOT, title: Expiry counter,
        description: Read a counter before and after expiry, owner: tests}
intents:
  - {id: EXPIRY_COUNTER, description: Read the counter, examples: {en: [check counter]}}
requires: {assurance: L0, channels: [CLI]}
defaults: {on_prompt_expired: recover}
context:
  counter: {type: engine.Counter, source: COMPUTED}
  seeded: {type: engine.Counter, source: COMPUTED}
  subject: {type: string, source: COMPUTED}
  recovered: {type: bool, source: COMPUTED}
entry: setup
nodes:
  setup: {type: SET, set: {ctx.subject: "'seeded'"}, edges: {next: seed}}
  seed:
    type: ACT
    tool: engine.counter.increment
    input: {namespace: "'expiry'", subject: ctx.subject, event_ref: "'seed'", window: "duration('1h')"}
    idempotency_key: "'seed'"
    save_as: ctx.seeded
    edges: {confirmed: read, failed: other, unknown: other}
  read:
    type: FETCH
    calls:
      current: {tool: engine.counter.get, input: {namespace: "'expiry'", subject: ctx.subject},
                save_as: ctx.counter}
    edges: {next: route, error: other}
  route:
    type: BRANCH
    edges:
      next:
        - {when: "ctx.counter.count != 0", to: dialog}
        - {when: "ctx.counter.count == 0", to: done}
        - {to: other}
  dialog: {type: SUBGRAPH, graph: expiry_prompt@1, edges: {RETURNED: other}}
  recover: {type: SET, set: {RECOVERY_WRITE}, edges: {next: read}}
  done: {type: COMPLETE, outcome: COMPLETED}
  other: {type: COMPLETE, outcome: OTHER}
""".replace(
            "RECOVERY_WRITE",
            """ctx.subject: "'empty'" """ if changes_subject else 'ctx.recovered: "true"',
        ),
        encoding="utf-8",
    )
    world = load_coverage_world(graph, env, graphs_dir=tmp_path)
    path = next(
        path
        for path in enumerate_paths(
            world.graph, CoverageCriterion.SIMPLE_PATHS, subgraphs=world.subgraphs
        )
        if path.outcome == "COMPLETED"
        and any(step.edge.id == "expiry_prompt/ask->recover:prompt_expiry" for step in path.steps)
    )
    generated = ScenarioSynthesizer().from_path(path, GenerationWorld(world))
    report = await local_check(world, [dict(generated.scenario)], follow_path=True)
    (checked,) = report.scenarios
    assert (checked.status == ScenarioStatus.PASSED) == changes_subject, checked.failures
    assert (checked.edges_taken == tuple(step.edge.id for step in path.steps)) == changes_subject
    assert (generated.diagnosis.category if generated.diagnosis else None) == (
        None if changes_subject else "DATA_CHANGES_MID_RUN"
    )
