/**
 * The pure parts of the views on the flow canvas: step search (`features/flow-canvas/model/search.ts`), a
 * test's path read from its named steps or walked from its script (`features/flow-canvas/model/run-path.ts`), the diff
 * marks the flow canvas draws (`features/flow-canvas/model/marks.ts`), and the layout chosen for the measured canvas
 * (`metrics.canvasFor`, `arrange` with `canvas`), with the big graph's Fit on the version and diff
 * pages' canvas.
 */
import { existsSync, readFileSync } from "node:fs"

import { describe, expect, it } from "vitest"
import { parse } from "yaml"

import { diffOverlay } from "@/entities/flow/model/diff-overlay"
import type { CanvasHighlight } from "@/entities/flow/model/highlight"
import { exitsOf } from "@/entities/flow/model/path"
import { splitStage } from "@/entities/flow/model/stages"
import { vocabularyFrom } from "@/entities/flow/model/vocabulary"
import { arrange } from "@/features/flow-canvas/model/arrange"
import { lineDiff, stepDiff, stepDiffMessages } from "@/features/flow-canvas/model/marks"
import {
  CANVAS,
  CANVAS_STEP,
  canvasFor,
  fitZoomFor,
  TOP_RESERVE,
} from "@/features/flow-canvas/model/metrics"
import { scenarioPath } from "@/features/flow-canvas/model/run-path"
import { findSteps, searchCount, stepMatch } from "@/features/flow-canvas/model/search"
import { readingOrder } from "@/features/flow-canvas/model/stage-frames"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonObject } from "@/shared/lib/json"

import { editorCatalogFixture } from "./editorFixtures"
import { catalogFixture, engineGraphsDir, graphFixture, graphFixtures } from "./fixtures"
import { jsonAt, objectAt } from "./support/json"

const editor = editorCatalogFixture()
const vocabulary = vocabularyFrom({
  tools: editor.tools,
  types: editor.types,
  subgraphs: catalogFixture().subgraphs,
  eventSources: editor.eventSources,
})
const BIG = graphFixture("restart_instance")
const TIMEOUT = 60_000

const T = (text: string) => ({ mode: "TEMPLATE", text: { en: { default: text } } })
const SMALL: JsonObject = {
  graph: { id: "small", version: 1, kind: "ROOT" },
  entry: "greet",
  nodes: {
    greet: { type: "INFORM", title: "Greet", message: "m_hi", edges: { next: "ask_ok" } },
    ask_ok: {
      type: "CONFIRM",
      title: "Ask all good",
      prompt: "q_ok",
      edges: { yes: "tell_good", no: "bye" },
    },
    tell_good: { type: "RESPOND", title: "Tell good", message: "m_good", edges: { next: "done" } },
    bye: { type: "RESPOND", title: "Say bye", message: "m_bye", edges: { next: "done" } },
    done: { type: "COMPLETE", title: "Done", outcome: "DONE" },
  },
  responses: {
    m_hi: T("Hello there."),
    q_ok: T("All good?"),
    m_good: T("Great to hear."),
    m_bye: T("Bye now."),
  },
}

describe("search: the steps whose words hold the query", () => {
  it("finds by name and by message, ignoring case and spaces, in the document order", () => {
    expect(findSteps({ spec: SMALL, vocabulary, query: "  great TO " })).toEqual(["tell_good"])
    expect(findSteps({ spec: SMALL, vocabulary, query: "ask all" })).toEqual(["ask_ok"])
    expect(findSteps({ spec: SMALL, vocabulary, query: "e" })).toEqual(
      Object.keys(asObject(SMALL.nodes)),
    )
    expect(findSteps({ spec: SMALL, vocabulary, query: "no such words" })).toEqual([])
    expect(findSteps({ spec: SMALL, vocabulary, query: "   " })).toEqual([])
  })

  it("finds by the name the canvas draws, when it is given", () => {
    const names = new Map([["done", "Finish: all sorted"]])

    expect(findSteps({ spec: SMALL, vocabulary, query: "all sorted" })).toEqual([])
    expect(findSteps({ spec: SMALL, vocabulary, query: "all sorted", names })).toEqual(["done"])
  })

  it("finds a message’s words on the big graph", () => {
    expect(
      findSteps({ spec: BIG.spec, vocabulary, query: "It usually takes five minutes" }),
    ).toEqual(["tell_started"])
  })

  it("steps through the matches both ways, wrapping, and says where it is", () => {
    expect(stepMatch({ count: 0, current: -1, step: 1 })).toBe(-1)
    expect(stepMatch({ count: 3, current: -1, step: 1 })).toBe(0)
    expect(stepMatch({ count: 3, current: -1, step: -1 })).toBe(2)
    expect(stepMatch({ count: 3, current: 2, step: 1 })).toBe(0)
    expect(stepMatch({ count: 3, current: 0, step: -1 })).toBe(2)
    expect(searchCount({ count: 0, current: -1 })).toBe("none")
    expect(searchCount({ count: 3, current: -1 })).toBe("3 found")
    expect(searchCount({ count: 3, current: 1 })).toBe("2 of 3")
  })
})

describe("a test's path: named steps, else walked from the script", () => {
  it("a test that names its steps is read by the builder’s reader, not approximated", () => {
    const exits = exitsOf(SMALL, vocabulary)
    const named = scenarioPath({
      spec: SMALL,
      scenario: { assert: { visited: ["tell_good"], outcome: "DONE" } },
      exits,
    })

    expect(named.approximate).toBe(false)
    expect(named.steps.map((s) => s.nodeId)).toEqual(["greet", "ask_ok", "tell_good", "done"])
  })

  it("a test that only scripts the customer is walked, answer by answer, and marked approximate", () => {
    const exits = exitsOf(SMALL, vocabulary)
    const yes = scenarioPath({
      spec: SMALL,
      scenario: { script: [{ user: "hi" }, { user: { button: "yes" } }] },
      exits,
    })

    expect(yes.approximate).toBe(true)
    expect(yes.steps.map((s) => s.nodeId)).toEqual(["greet", "ask_ok", "tell_good", "done"])
    // Each step after the first is entered by the edge taken (the canvas lights those lines).
    expect(yes.steps.slice(1).map((s) => s.via)).toEqual([
      ["greet--next--0"],
      ["ask_ok--yes--0"],
      ["tell_good--next--0"],
    ])
    const no = scenarioPath({
      spec: SMALL,
      scenario: { script: [{ user: "hi" }, { user: "no thanks" }] },
      exits,
    })

    expect(no.steps.map((s) => s.nodeId)).toEqual(["greet", "ask_ok", "bye", "done"])
    // A script that stops before the question stops the walk there.
    expect(
      scenarioPath({ spec: SMALL, scenario: { script: [{ user: "hi" }] }, exits }).steps.map(
        (s) => s.nodeId,
      ),
    ).toEqual(["greet", "ask_ok"])
  })

  it("every seeded test of every stored graph gives a path that starts at the start (graphs/*/tests.yaml)", () => {
    let seen = 0

    for (const f of graphFixtures()) {
      const file = `${engineGraphsDir}${f.graph_id}/tests.yaml`

      if (!existsSync(file)) continue

      const tests = asObject(jsonAt(parse(readFileSync(file, "utf8")), file)).scenarios
      const exits = exitsOf(f.spec, vocabulary)

      for (const t of Array.isArray(tests) ? tests : []) {
        const { steps } = scenarioPath({ spec: f.spec, scenario: t, exits })

        if (steps.length) expect(defined(steps[0], "first step").nodeId).toBe(f.spec.entry)

        seen++
      }
    }

    expect(seen).toBeGreaterThan(10)
  })
})

describe("diff marks on the flow canvas", () => {
  const a = BIG.spec
  const b = structuredClone(a)
  const nodes = objectAt(b.nodes, "nodes")

  delete nodes.show_health

  for (const raw of Object.values(nodes)) {
    const edges = asObject(objectAt(raw, "node").edges)

    for (const [label, to] of Object.entries(edges))
      if (to === "show_health") edges[label] = "confirm_restart"
  }

  nodes.say_thanks = {
    type: "RESPOND",
    message: "restart_started",
    edges: { next: "await_restart" },
  }
  objectAt(objectAt(nodes.tell_started, "tell_started").edges, "tell_started.edges").next =
    "say_thanks"
  nodes.send_restart = { ...objectAt(nodes.send_restart, "send_restart"), description: "changed" }
  const { highlight } = diffOverlay({ a, b })

  it("marks steps added, removed and changed, with what changed", () => {
    expect(stepDiff(highlight, "show_health")).toBe("removed")
    expect(stepDiff(highlight, "say_thanks")).toBe("added")
    expect(stepDiff(highlight, "send_restart")).toBe("changed")
    expect(stepDiffMessages(highlight, "send_restart")).toContain("+ description")
    expect(stepDiff(highlight, "check_result")).toBeNull()
    expect(stepDiffMessages(highlight, "check_result")).toEqual([])
    expect(stepDiff(null, "send_restart")).toBeNull()
  })

  it("a line carries the strongest mark of the exits it draws; findings are not diff marks", () => {
    expect(lineDiff(highlight, ["say_thanks--next--0"])).toBe("added")
    expect(lineDiff(highlight, ["tell_started--next--0"])).toBe("changed")
    const mixed: CanvasHighlight = {
      nodes: new Map([["x", { kind: "error" }]]),
      edges: new Map([
        ["x--a--0", "changed"],
        ["x--b--0", "removed"],
        ["x--c--0", "added"],
        ["x--d--0", "error"],
      ]),
    }

    expect(lineDiff(mixed, ["x--a--0", "x--c--0"])).toBe("added")
    expect(lineDiff(mixed, ["x--a--0", "x--b--0", "x--c--0"])).toBe("removed")
    expect(lineDiff(mixed, ["x--d--0"])).toBeNull()
    expect(lineDiff(mixed, [])).toBeNull()
    expect(stepDiff(mixed, "x")).toBeNull()
  })
})

describe("the layout is chosen for the measured canvas", () => {
  it("a measured size: the top reserve taken off, rounded down; too small is no canvas", () => {
    expect(canvasFor({ width: 1220, height: 878 })).toEqual({ width: 1220, height: 820 })
    expect(canvasFor({ width: 1229, height: 899 })).toEqual({ width: 1220, height: 840 })
    const size = defined(canvasFor({ width: 1433, height: 838 }), "canvas size")

    expect(size.width % CANVAS_STEP).toBe(0)
    expect(size.height).toBeLessThanOrEqual(838 - TOP_RESERVE)
    expect(canvasFor({ width: 0, height: 0 })).toBeNull()
    expect(canvasFor({ width: 150, height: 900 })).toBeNull()
  })

  it(
    "restart_instance Fits at ≥ 35% on the draft, version and diff pages’ canvas at 1600×1000",
    async () => {
      // The canvas the pages measure in a 1600×1000 window: the draft (palette on the left), the
      // version and diff pages (72 px menu, 380 px side panel), and the 1600×1000 the metrics assume.
      for (const [w, h] of [
        [1432, 838],
        [1148, 856],
        [1600, CANVAS.height + TOP_RESERVE],
      ] as const) {
        const canvas = defined(canvasFor({ width: w, height: h }), "canvas size")
        const a = await arrange({
          spec: BIG.spec,
          vocabulary,
          options: { showAll: false, rows: "auto", canvas },
        })

        expect(a.metrics.fitZoom, `${w}×${h}`).toBeGreaterThanOrEqual(0.35)
        expect(a.metrics.fitZoom).toBeCloseTo(
          fitZoomFor({ width: a.laid.width, height: a.laid.height, canvas }),
          6,
        )
        expect(a.metrics.overlaps).toBe(0)
      }
    },
    TIMEOUT,
  )

  it(
    "the same size gives the same layout; another shape of canvas may choose another",
    async () => {
      const wide = { width: 1600, height: 820 }
      const tall = { width: 900, height: 1400 }
      const one = await arrange({
        spec: BIG.spec,
        vocabulary,
        options: {
          showAll: false,
          rows: "auto",
          canvas: wide,
        },
      })
      const again = await arrange({
        spec: BIG.spec,
        vocabulary,
        options: {
          showAll: false,
          rows: "auto",
          canvas: wide,
        },
      })
      const position = (x: typeof one) =>
        [...x.laid.nodes.values()].map((p) => `${p.node.id}@${p.x},${p.y}`)

      expect(position(again)).toEqual(position(one))
      const other = await arrange({
        spec: BIG.spec,
        vocabulary,
        options: {
          showAll: false,
          rows: "auto",
          canvas: tall,
        },
      })

      // Each is the best for its own canvas.
      expect(other.metrics.fitZoom).toBeGreaterThanOrEqual(
        fitZoomFor({ width: one.laid.width, height: one.laid.height, canvas: tall }) - 1e-6,
      )
      expect(one.metrics.fitZoom).toBeGreaterThanOrEqual(
        fitZoomFor({ width: other.laid.width, height: other.laid.height, canvas: wide }) - 1e-6,
      )
    },
    TIMEOUT,
  )

  it(
    "without stages, rows are cut for the measured canvas too (a small graph)",
    async () => {
      const g = defined(
        graphFixtures().find((f) => f.graph_id === "resolution_check"),
        "graph fixture resolution_check",
      )
      const narrow = { width: 600, height: 900 }
      const a = await arrange({
        spec: g.spec,
        vocabulary,
        options: { showAll: false, rows: "auto", canvas: narrow },
      })
      const fixed = await arrange({
        spec: g.spec,
        vocabulary,
        options: { showAll: false, rows: "auto" },
      })

      expect(a.metrics.fitZoom).toBeGreaterThanOrEqual(
        fitZoomFor({ width: fixed.laid.width, height: fixed.laid.height, canvas: narrow }) - 1e-6,
      )
    },
    TIMEOUT,
  )
})

describe('"Start a new stage at" in reading order (rows first)', () => {
  it(
    "on restart_instance laid out for each page’s canvas, a split moves the step picked and those after it",
    async () => {
      for (const canvas of [
        defined(canvasFor({ width: 1432, height: 838 }), "canvas size"),
        defined(canvasFor({ width: 1220, height: 878 }), "canvas size"),
        defined(canvasFor({ width: 1432, height: 818 }), "canvas size"),
      ]) {
        const a = await arrange({
          spec: BIG.spec,
          vocabulary,
          options: { showAll: false, rows: "auto", canvas },
        })
        const stages = a.model.flowStages
        const order = (id: string) => {
          const p = a.laid.nodes.get(id)

          return p ? readingOrder(p) : Number.MAX_SAFE_INTEGER
        }

        for (const stage of stages) {
          const drawn = stage.nodes
            .filter((id) => a.laid.nodes.has(id))
            .toSorted((x, y) => order(x) - order(y))

          for (const at of drawn.slice(1)) {
            const split = splitStage({ stages, stageId: stage.id, atNode: at, order })
            const made = defined(
              split.find((s) => !stages.some((t) => t.id === s.id)),
              "new stage from the split",
            )
            const kept = defined(
              split.find((s) => s.id === stage.id),
              `stage ${stage.id} after the split`,
            )

            // The step picked and every step after it in reading order move; every one before stays.
            expect(made.nodes, `${stage.id} at ${at}`).toContain(at)
            expect(made.nodes.every((id) => order(id) >= order(at))).toBe(true)
            expect(kept.nodes.every((id) => order(id) < order(at))).toBe(true)
            expect(kept.nodes).toContain(drawn[0])
          }
        }
      }
    },
    TIMEOUT,
  )
})
