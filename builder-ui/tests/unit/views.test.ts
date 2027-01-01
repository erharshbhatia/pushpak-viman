/**
 * The path view (paths from a test, from a run, a picked route) and the outline view
 * (a workflow as an indented script), over every committed fixture.
 */
import { existsSync, readFileSync } from "node:fs"

import { describe, expect, it } from "vitest"
import { parse } from "yaml"

import { recordRun, runKey, useLastRuns } from "@/entities/flow/model/last-run"
import {
  exitsOf,
  extendRoute,
  pathFromScenario,
  pathFromVisits,
  pathMarks,
  routeStart,
  type PathVisit,
} from "@/entities/flow/model/path"
import { vocabularyFrom } from "@/entities/flow/model/vocabulary"
import { lineText, outlineOf, outlineText } from "@/features/flow-canvas/model/outline"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

import { editorCatalogFixture } from "./editorFixtures"
import { engineGraphsDir, graphFixture, graphFixtures } from "./fixtures"
import { listAt, objectAt, textAt } from "./support/json"

const editor = editorCatalogFixture()
const vocabulary = vocabularyFrom({
  tools: editor.tools,
  types: editor.types,
  subgraphs: editor.subgraphs,
  eventSources: editor.eventSources,
})

const ids = (spec: JsonObject) => Object.keys(asObject(spec.nodes))

describe("outline over every fixture", () => {
  for (const fixture of graphFixtures()) {
    describe(`${fixture.graph_id}@${fixture.version}`, () => {
      const outline = outlineOf(fixture.spec, vocabulary)
      const text = outlineText(outline)

      it("is deterministic", () => {
        expect(outlineText(outlineOf(fixture.spec, vocabulary))).toBe(text)
      })

      it("places every step exactly once", () => {
        const placed = outline.lines.flatMap((l) =>
          l.parts.filter((p) => p.kind === "step").map((p) => p.nodeId),
        )

        expect([...placed].toSorted()).toEqual([...ids(fixture.spec)].toSorted())
      })

      it("links every line but a heading to a card of this workflow", () => {
        const known = new Set(ids(fixture.spec))

        for (const line of outline.lines) {
          if (line.role === "heading") continue

          expect(line.nodeId, lineText(line)).not.toBeNull()
          expect(known.has(defined(line.nodeId, "line node id"))).toBe(true)

          for (const part of line.parts)
            if (part.kind !== "text") expect(known.has(part.nodeId)).toBe(true)
        }
      })

      it("shows names only: no ids, codes, ctx paths or template tags", () => {
        const generated = ids(fixture.spec).filter((id) => id.includes("_"))

        for (const id of generated) expect(text, `id ${id}`).not.toMatch(new RegExp(`\\b${id}\\b`))

        expect(text).not.toMatch(/\bctx\b|\bparams\.|\{\{|\{%|@\d/)
        expect(text).not.toMatch(/\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b/)
        expect(text).not.toMatch(/business_error|choice\.|option\./)
      })

      it('numbers steps uniquely and points "back to" only at a step above', () => {
        const numbers = [...outline.numbers.values()]

        expect(new Set(numbers).size).toBe(numbers.length)
        const seen = new Set<string>()

        for (const line of outline.lines) {
          if (line.number) seen.add(line.number)

          for (const part of line.parts) {
            const back = /↺ back to step ([\d.]+)/.exec(part.text)

            if (back)
              expect(seen.has(defined(back[1], "loop-back step number")), part.text).toBe(true)
          }
        }
      })
    })
  }
})

describe("outline of restart_instance", () => {
  const outline = outlineOf(graphFixture("restart_instance").spec, vocabulary)
  const text = outlineText(outline)

  it("opens with how a customer starts it, title on top", () => {
    const [title, , trigger, first] = text.split("\n")

    expect(title).toBe("Restart an instance")
    expect(trigger).toMatch(
      /^When a customer says “restart my instance”.*\(or picks “.+” on the menu\)$/,
    )
    expect(first).toMatch(/^1\. /)
  })

  it('indents branches with plain conditions, and loops read "↺ back to step N"', () => {
    expect(text).toMatch(/\n {3}- If .+ → /)
    expect(text).toMatch(/↺ back to step \d+/)
    expect(text).toMatch(/\n {6}3\.1\. /)
  })

  it('lists shared endings once and refers to them as "→ <ending>"', () => {
    const endings = text.slice(text.indexOf("How it ends"))

    expect(endings).toMatch(/■ Finish: restarted/)
    expect(text.match(/■ Finish: not restarted/g)).toHaveLength(1)
    expect(
      defined(text.match(/→ Finish: not restarted/g), "links to Finish: not restarted").length,
    ).toBeGreaterThan(3)
  })
})

describe("outline of a reusable part", () => {
  it('starts "When another workflow runs this one"', () => {
    const text = outlineText(outlineOf(graphFixture("find_account").spec, vocabulary))

    expect(text.split("\n")[2]).toBe("When another workflow runs this one")
  })
})

describe("path from a test", () => {
  const fixture = graphFixture("restart_instance")
  const spec = fixture.spec
  const exits = exitsOf(spec, vocabulary)
  // R1 of graphs/restart_instance/tests.yaml: one instance is restarted.
  const r1: JsonValue = {
    id: "R1",
    title: "One instance is restarted and the update arrives",
    script: [
      { user: "restart my instance" },
      { expect: { status: "AWAITING_INPUT", cursor: "find_account/confirm_account" } },
      { user: { button: "yes" } },
      { expect: { cursor: "confirm_restart" } },
      { expect: { cursor: "ask_cause" } },
      { expect: { status: "WAITING_EVENT", cursor: "await_restart" } },
      { expect: { cursor: "another_instance" } },
      { expect: { cursor: "collect_feedback/ask_score" } },
      { expect: { status: "COMPLETED" } },
    ],
    assert: {
      outcome: "RESTARTED",
      visited: [
        "find_customer",
        "load_instances",
        "how_many",
        "use_only_one",
        "read_restarts",
        "decide_cooldown",
        "start_counts",
        "load_health",
        "remember_status",
        "show_health",
        "confirm_restart",
        "ask_cause",
        "check_status",
        "compare_status",
        "send_restart",
        "tell_started",
        "await_restart",
        "route_update",
        "finished_by_update",
        "check_result",
        "tell_restarted",
        "count_restart",
        "another_instance",
        "ask_feedback",
      ],
    },
  }

  it("starts at the first step, passes every visited step in order and ends at the outcome", () => {
    const steps = pathFromScenario({ spec, scenario: r1, exits }).map((s) => s.nodeId)

    expect(steps[0]).toBe(spec.entry)
    const visited = listAt(asObject(asObject(r1).assert).visited, "assert.visited").map((step, i) =>
      textAt(step, `assert.visited[${i}]`),
    )
    let at = -1

    for (const id of visited) {
      const next = steps.indexOf(id, at + 1)

      expect(next, id).toBeGreaterThan(at)
      at = next
    }

    expect(steps.at(-1)).toBe("done_restarted")
  })

  it("joins consecutive steps by a real edge", () => {
    const steps = pathFromScenario({ spec, scenario: r1, exits })

    for (let i = 1; i < steps.length; i++) {
      const step = defined(steps[i], `step ${i}`)

      expect(step.via, step.nodeId).toHaveLength(1)
      const from = defined(steps[i - 1], "previous step").nodeId

      expect(
        defined(exits.get(from), `exits of ${from}`).some(
          (e) => e.edgeId === step.via[0] && e.target === step.nodeId,
        ),
      ).toBe(true)
    }

    const marks = pathMarks(steps)

    expect(marks.nodes.has("send_restart")).toBe(true)
    expect(marks.edges.size).toBe(steps.length - 1)
  })

  it("is empty when the workflow has no start, and jumps to a step it cannot reach", () => {
    expect(pathFromScenario({ spec: { nodes: {} }, scenario: r1 })).toEqual([])
    const expired = pathFromScenario({
      spec,
      scenario: { script: [{ expect: { cursor: "expired_close" } }] },
      exits,
    })

    expect(expired.map((s) => s.nodeId)).toEqual([spec.entry, "expired_close"])
    expect(defined(expired[1], "second expired route").via).toEqual([])
  })

  it("passes every visited step of every seeded test (graphs/*/tests.yaml)", () => {
    let checked = 0

    for (const f of graphFixtures()) {
      const file = `${engineGraphsDir}${f.graph_id}/tests.yaml`

      if (!existsSync(file)) continue

      const tests = objectAt(parse(readFileSync(file, "utf8")), file).scenarios

      for (const t of Array.isArray(tests) ? tests : []) {
        const steps = pathFromScenario({ spec: f.spec, scenario: t }).map((s) => s.nodeId)

        expect(steps[0]).toBe(f.spec.entry)
        const visited = asObject(asObject(t).assert).visited
        const name = JSON.stringify(asObject(t).id)

        for (const raw of Array.isArray(visited) ? visited : []) {
          // A reusable part's own tests name its steps by frame path (`collect_feedback/ask_note`).
          const id = (typeof raw === "string" ? raw : "").replace(`${f.graph_id}/`, "")
          const flow = id.includes("/") ? id.slice(0, id.indexOf("/")) : null
          // A step inside a reused flow: the path passes the step that runs that flow.
          const runs = (n: string) => {
            const graph = asObject(asObject(f.spec.nodes)[n]).graph

            return typeof graph === "string" && graph.startsWith(`${flow}@`)
          }

          // (A step or flow the test harness runs beside this one is not on its path.)
          if (flow ? !ids(f.spec).some(runs) : !ids(f.spec).includes(id)) continue

          if (flow) expect(steps.some(runs), `${name} ${id}`).toBe(true)
          else expect(steps, `${name} ${id}`).toContain(id)
        }

        checked++
      }
    }

    expect(checked).toBeGreaterThan(20)
  })
})

const visit = (
  seq: number,
  node_id: string,
  edge_label: string | null,
  to_node_id: string | null,
): PathVisit => ({
  seq,
  node_id,
  edge_label,
  to_node_id,
})

describe("path from a run", () => {
  const spec = graphFixture("restart_instance").spec

  it("follows the visits in order, each joined by the edge it left by", () => {
    const visits = [
      visit(3, "read_restarts", "next", "decide_cooldown"),
      visit(1, "find_customer", "FOUND", "load_instances"),
      visit(2, "load_instances", "next", "how_many"),
      visit(9, "not_in_this_graph", null, null),
    ]
    const steps = pathFromVisits({ spec, visits })

    expect(steps.map((s) => s.nodeId)).toEqual(["find_customer", "load_instances", "read_restarts"])
    expect(defined(steps[1], "second step").via).toEqual(["find_customer--FOUND--0"])
    // how_many was not visited: no edge into read_restarts from load_instances.
    expect(defined(steps[2], "third step").via).toEqual([])
  })

  it("counts a step visited again in place once", () => {
    const steps = pathFromVisits({
      spec,
      visits: [visit(1, "confirm_restart", null, null), visit(2, "confirm_restart", "yes", "x")],
    })

    expect(steps.map((s) => s.nodeId)).toEqual(["confirm_restart"])
  })

  it("keeps the visits of the workflow itself, per draft or version", () => {
    recordRun({
      target: { kind: "draft", graph_id: "restart_instance" },
      installedAs: "restart_instance@draft:3",
      visits: [
        { ...visit(1, "find_customer", null, null), graph: "restart_instance@draft:3" },
        { ...visit(2, "confirm_account", null, null), graph: "find_account@1" },
      ],
    })
    const kept =
      useLastRuns.getState().runs[runKey({ kind: "draft", graph_id: "restart_instance" })]

    expect(kept?.map((v) => v.node_id)).toEqual(["find_customer"])
    expect(runKey({ kind: "version", graph_id: "restart_instance", version: 2 })).toBe(
      "restart_instance@2",
    )
  })
})

describe("a picked route", () => {
  it("starts at the first step and grows one way out at a time", () => {
    const spec = graphFixture("restart_instance").spec
    const exits = exitsOf(spec, vocabulary)
    let steps = routeStart(spec)

    expect(steps.map((s) => s.nodeId)).toEqual([spec.entry])
    const out = defined(
      exits.get(defined(steps[0], "first step").nodeId),
      "exits of the first step",
    )

    expect(out.map((e) => e.words)).toEqual(["Found", "Not found"])
    steps = extendRoute(steps, defined(out[0], "first exit"))
    expect(steps.at(-1)).toEqual({
      nodeId: defined(out[0], "first exit").target,
      via: [defined(out[0], "first exit").edgeId],
    })
  })
})
