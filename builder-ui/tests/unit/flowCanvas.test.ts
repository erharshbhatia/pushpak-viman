/**
 * The flow canvas's pure modules, on every stored graph: what is drawn and
 * what is folded (model), the rows the main path is cut into (rows), and the layout's quality
 * bar (layout + metrics).
 */
import { describe, expect, it } from "vitest"

import { specNodes } from "@/entities/flow"
import { vocabularyFrom } from "@/entities/flow/model/vocabulary"
import { arrange, type Arranged } from "@/features/flow-canvas/model/arrange"
import { describe as describeStep } from "@/features/flow-canvas/model/describe"
import {
  buildModel,
  GROUP_LABEL,
  groupOf,
  isFailureExit,
  kindLabel,
} from "@/features/flow-canvas/model/flow-model"
import { layoutModel } from "@/features/flow-canvas/model/layout"
import { fitZoomFor, measure, nameScaleAt, NAME_PX } from "@/features/flow-canvas/model/metrics"
import { defined } from "@/shared/lib/defined"
import { asObject } from "@/shared/lib/json"

import { editorCatalogFixture } from "./editorFixtures"
import { catalogFixture, graphFixture, graphFixtures } from "./fixtures"

const editor = editorCatalogFixture()
const vocabulary = vocabularyFrom({
  tools: editor.tools,
  types: editor.types,
  subgraphs: catalogFixture().subgraphs,
  eventSources: editor.eventSources,
})
const ALL = graphFixtures()
const BIG = graphFixture("restart_instance")
const TIMEOUT = 60_000

describe("model: what is drawn and what is folded", () => {
  it("folds real failures only; skipped, timed out and no reply are ordinary branches", () => {
    for (const label of ["error", "unknown", "failed"])
      expect(isFailureExit({ type: "ACT", label })).toBe(true)

    for (const label of ["skip", "timeout", "exhausted", "sla_breach", "no_reply"])
      expect(isFailureExit({ type: "ACT", label })).toBe(false)

    expect(isFailureExit({ type: "WAIT_EVENT", label: "timeout" })).toBe(false)
    expect(isFailureExit({ type: "CONFIRM", label: "yes" })).toBe(false)
  })

  it.each(ALL.map((g) => [g.graph_id, g] as const))(
    "%s: every exit is drawn, badged or an ending’s",
    (_, g) => {
      const model = buildModel({ spec: g.spec, vocabulary, options: { showAll: false, rows: 1 } })
      const drawn = new Set(model.edges.map((e) => e.id))
      const nodeIds = new Set(model.nodes.map((n) => n.id))

      for (const e of model.edges) {
        expect(nodeIds.has(e.source), `${e.id} source`).toBe(true)
        expect(nodeIds.has(e.target), `${e.id} target`).toBe(true)
      }

      let folded = 0

      for (const [stepId, exits] of model.exits) {
        for (const exit of exits) {
          if (exit.drawnAs) expect(drawn.has(exit.drawnAs)).toBe(true)
          else if (!model.endings.has(stepId)) {
            expect(exit.failure, `${exit.edgeId} hidden but not a failure`).toBe(true)
            folded++
          }
        }
      }

      expect(folded).toBe(model.hiddenExits)
      // Every step of the document is in the model's exits, and every non-ending step is drawn.
      expect(model.exits.size).toBe(Object.keys(asObject(g.spec.nodes)).length)

      for (const id of model.exits.keys())
        if (!model.endings.has(id)) expect(nodeIds.has(id)).toBe(true)
    },
  )

  it('restart_instance: failures fold into badges; "Show all exits" draws every one', () => {
    const folded = buildModel({ spec: BIG.spec, vocabulary, options: { showAll: false, rows: 1 } })
    const all = buildModel({ spec: BIG.spec, vocabulary, options: { showAll: true, rows: 1 } })

    expect(folded.stepCount).toBe(61)
    expect(folded.hiddenExits).toBeGreaterThan(0)
    expect(folded.usualFailure).not.toBeNull()
    expect(folded.nodes.some((n) => n.failBadge !== null)).toBe(true)
    expect(all.hiddenExits).toBe(0)
    expect(all.edges.length).toBeGreaterThan(folded.edges.length)
    expect(folded.spine[0]).toBe(folded.entry)
  })
})

describe("rows: the main path cut into rows", () => {
  it.each([2, 3, 4, 6])(
    "restart_instance in %i rows: each step in one row, the main path in order",
    (k) => {
      const model = buildModel({ spec: BIG.spec, vocabulary, options: { showAll: false, rows: k } })
      // Up to k rows of the main path, plus one for steps only failures reach (not on any line).
      const pathRows = model.stages.filter((st) => st.id !== "unreached")

      expect(pathRows.length).toBeGreaterThan(1)
      expect(pathRows.length).toBeLessThanOrEqual(k)
      expect(model.stages.length - pathRows.length).toBeLessThanOrEqual(1)
      const rowOf = new Map<string, number>()

      model.stages.forEach((st, i) =>
        st.nodes.forEach((id) => {
          expect(rowOf.has(id), `${id} in two rows`).toBe(false)
          rowOf.set(id, i)
        }),
      )
      const spineRows = model.spine
        .filter((id) => rowOf.has(id))
        .map((id) => defined(rowOf.get(id), `row of ${id}`))

      for (let i = 1; i < spineRows.length; i++)
        expect(spineRows[i]).toBeGreaterThanOrEqual(defined(spineRows[i - 1], "previous spine row"))
    },
  )
})

describe("metrics", () => {
  it("Fit zoom is clamped to 5%..100% and names grow when zoomed out", () => {
    expect(fitZoomFor({ width: 100, height: 100 })).toBe(1)
    expect(fitZoomFor({ width: 1e6, height: 1e6 })).toBe(0.05)
    expect(nameScaleAt(1)).toBe(1)
    expect(nameScaleAt(0.75)).toBe(1)
    expect(nameScaleAt(0.5)).toBe(1.5)
    expect(nameScaleAt(0.6)).toBeCloseTo(1.25)
  })
})

describe("layout: the quality bar on every stored graph (default view)", () => {
  const arranged = new Map<string, Promise<Arranged>>()
  const arrangedOf = (id: string) => {
    const g = defined(
      ALL.find((x) => x.graph_id === id),
      `graph fixture ${id}`,
    )

    if (!arranged.has(id))
      arranged.set(
        id,
        arrange({ spec: g.spec, vocabulary, options: { showAll: false, rows: "auto" } }),
      )

    return defined(arranged.get(id), `arranged layout of ${id}`)
  }

  it.each(ALL.map((g) => [g.graph_id] as const))(
    "%s: no overlaps, no label collisions, a straight main path",
    async (id) => {
      const { metrics: m } = await arrangedOf(id)

      expect(m.overlaps).toBe(0)
      expect(m.labelOverlaps).toBe(0)
      expect(m.spineCrossings).toBe(0)
      expect(m.edgesPerNode).toBeLessThanOrEqual(1.2)
      expect(m.fitZoom).toBeGreaterThanOrEqual(0.35)
    },
    TIMEOUT,
  )

  it(
    "restart_instance (61 steps) fits a 1600×1000 window readably: Fit ≥ 35%, names ≥ 8 px",
    async () => {
      const { metrics: m, rows } = await arrangedOf("restart_instance")

      expect(m.steps).toBe(61)
      expect(rows).toBeGreaterThan(1)
      expect(m.fitZoom).toBeGreaterThanOrEqual(0.35)
      expect(NAME_PX * nameScaleAt(m.fitZoom) * m.fitZoom).toBeGreaterThanOrEqual(8)
      // One line is the worst case the rows exist for.
      const line = buildModel({ spec: BIG.spec, vocabulary, options: { showAll: false, rows: 1 } })

      expect(measure({ model: line, laid: await layoutModel(line) }).fitZoom).toBeLessThan(
        m.fitZoom,
      )
    },
    TIMEOUT,
  )

  it(
    "what is measured is what is drawn: every node placed, every line has a path",
    async () => {
      const { model, laid } = await arrangedOf("restart_instance")

      expect(laid.nodes.size).toBe(model.nodes.length)

      for (const r of laid.edges) {
        expect(r.path.startsWith("M")).toBe(true)
        expect(r.points.length).toBeGreaterThanOrEqual(2)
      }
    },
    TIMEOUT,
  )
})

describe("describe: the drawer’s sentence", () => {
  it.each(ALL.map((g) => [g.graph_id, g] as const))("%s: every step says what it does", (_, g) => {
    for (const node of specNodes(g.spec)) {
      const d = describeStep({ node, spec: g.spec, vocabulary })

      expect(d.sentence.length, node.id).toBeGreaterThan(0)
    }
  })
})

describe("kind line: words, never the type code", () => {
  it("names the group and the friendly kind", () => {
    expect(kindLabel("CONFIRM")).toBe(`${GROUP_LABEL[groupOf("CONFIRM")]} · Ask a yes/no question`)
    expect(kindLabel("WAIT_EVENT")).toBe(
      `${GROUP_LABEL[groupOf("WAIT_EVENT")]} · Wait for an event`,
    )
    expect(kindLabel("ACT")).toBe(`${GROUP_LABEL[groupOf("ACT")]} · Do an action in a system`)
  })

  it("never shows a type code, lower-cased or not", () => {
    for (const type of ["ACT", "WAIT_EVENT", "FETCH", "EXTRACT", "SUBGRAPH", "FAIL"]) {
      const words = kindLabel(type)

      expect(words).not.toContain(type)
      // The lower-cased code as its own word ('act', 'wait event'), as the drawer once showed it.
      expect(words).not.toMatch(new RegExp(`\\b${type.toLowerCase().replace("_", " ")}\\b`))
    }
  })

  it("a kind the catalog words do not know shows its group alone", () => {
    expect(kindLabel("SOMETHING_NEW")).toBe(GROUP_LABEL[groupOf("SOMETHING_NEW")])
  })
})

describe("every step is drawn", () => {
  it("a reply and an ending nothing leads to are drawn, so they can be opened and deleted", () => {
    const spec = {
      graph: { id: "g", version: 1, kind: "ROOT" },
      entry: "ask",
      nodes: {
        ask: {
          type: "CONFIRM",
          prompt: "q",
          edges: { yes: "tell", no: "done", exhausted: "done" },
        },
        tell: { type: "RESPOND", title: "Tell", message: "m", edges: { next: "done" } },
        spare: { type: "RESPOND", message: "m", edges: { next: "done" } },
        orphan_end: { type: "COMPLETE", outcome: "X" },
        done: { type: "COMPLETE", outcome: "DONE" },
      },
      responses: {},
    }
    const model = buildModel({ spec, vocabulary, options: { showAll: false, rows: 1 } })
    const drawn = new Set(model.nodes.map((n) => n.stepId))

    for (const id of Object.keys(spec.nodes)) expect(drawn.has(id), id).toBe(true)
  })
})
