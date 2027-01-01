/**
 * Stages on the flow canvas: the stages the
 * flow model resolves (suggested, or the author's saved ones), the layout one band per stage,
 * frames from where the nodes are drawn (hand placement included), a stage collapsed into a card
 * (a view: lines re-attached, nothing stored), the stage view's tiles, the drop into another
 * stage's frame, the closed-up → open mapping for a placement, and the stage edits on the
 * document (layout only: the spec, so its checksum, never changes; `layout.stages` is written
 * only after an author change; notes and sections are kept as they are).
 */
import { describe, expect, it } from "vitest"

import type { Point } from "@/entities/flow/model/canvas-node"
import { flowPositions, moveNodes, type FlowCopy } from "@/entities/flow/model/flow-edits"
import type { Stage } from "@/entities/flow/model/stages"
import { vocabularyFrom } from "@/entities/flow/model/vocabulary"
import { arrange } from "@/features/flow-canvas/model/arrange"
import { buildModel } from "@/features/flow-canvas/model/flow-model"
import {
  mergeWithNextIn,
  moveToStageIn,
  renameStageIn,
  resuggestStages,
  savedStages,
  splitStageIn,
  withStages,
  writeStages,
} from "@/features/flow-canvas/model/flow-stages"
import { layoutModel } from "@/features/flow-canvas/model/layout"
import { fitZoomFor, measure } from "@/features/flow-canvas/model/metrics"
import { openPosition, pinLaid } from "@/features/flow-canvas/model/positions"
import {
  boundsWith,
  collapseModel,
  hiddenIn,
  isStageCard,
  keepCollapsed,
  stageAtDrop,
  stageCardId,
  stageFrames,
  stageOfNode,
  stageOfStep,
  stageTiles,
  type FlowFrame,
} from "@/features/flow-canvas/model/stage-frames"
import { defined } from "@/shared/lib/defined"
import { asObject, canonical, type JsonObject } from "@/shared/lib/json"

import { editorCatalogFixture } from "./editorFixtures"
import { catalogFixture, demoGraphs, graphFixture, graphFixtures } from "./fixtures"

const editor = editorCatalogFixture()
const vocabulary = vocabularyFrom({
  tools: editor.tools,
  types: editor.types,
  subgraphs: catalogFixture().subgraphs,
  eventSources: editor.eventSources,
})
const ALL = graphFixtures()
const BIG = graphFixture("restart_instance").spec
const TIMEOUT = 60_000

const model = (
  spec: JsonObject,
  saved: Stage[] | null = null,
  rows: number | "stages" = "stages",
) => buildModel({ spec, vocabulary, options: { showAll: false, rows, saved } })

const inside = (r: { x: number; y: number; w: number; h: number }, f: FlowFrame) =>
  r.x >= f.x && r.y >= f.y && r.x + r.w <= f.x + f.width && r.y + r.h <= f.y + f.height
const overlap = (a: FlowFrame, b: FlowFrame) =>
  a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height

describe("the stages the flow model resolves", () => {
  it.each(ALL.map((g) => [g.graph_id, g.spec] as const))(
    "%s: every step that is not an ending in exactly one stage, the same every time",
    (_, spec) => {
      const m = model(spec)
      const counted = new Map<string, number>()

      for (const s of m.flowStages)
        for (const id of s.nodes) counted.set(id, (counted.get(id) ?? 0) + 1)

      const steps = Object.keys(asObject(spec.nodes)).filter((id) => !m.endings.has(id))

      expect([...counted.keys()].toSorted()).toEqual([...steps].toSorted())
      expect([...counted.values()].every((n) => n === 1)).toBe(true)
      expect(model(spec).flowStages).toEqual(m.flowStages)
      // "Show all exits" draws more lines; it never changes the stages.
      expect(
        buildModel({ spec, vocabulary, options: { showAll: true, rows: 1 } }).flowStages,
      ).toEqual(m.flowStages)
    },
  )

  it('restart_instance: five named stages, none "Not reached from the start" (failures count as ways in)', () => {
    const m = model(BIG)

    expect(m.flowStages).toHaveLength(5)
    expect(m.flowStages.map((s) => s.title)).not.toContain("Not reached from the start")

    for (const s of m.flowStages) expect(s.title).not.toMatch(/_/)
  })

  it("saved stages are kept: names, order, members; a step no saved stage holds joins its dominator’s", () => {
    const suggested = model(BIG).flowStages
    const [first, second, ...rest] = suggested
    const a = defined(first, "first suggested stage")
    const b = defined(second, "second suggested stage")
    const moved = defined(b.nodes[0], "first step of the second stage")
    const saved: Stage[] = [
      { ...a, title: "Who is it", nodes: [...a.nodes, moved] },
      { ...b, nodes: b.nodes.filter((id) => id !== moved) },
      ...rest,
    ]
    const m = model(BIG, saved)

    expect(defined(m.flowStages[0], "first stage").title).toBe("Who is it")
    expect(defined(m.flowStages[0], "first stage").nodes).toContain(moved)
    // Rows follow the stages: the moved step is drawn in the first band.
    expect(
      defined(
        m.nodes.find((n) => n.id === moved),
        `drawn step ${moved}`,
      ).stage,
    ).toBe(0)
    // A stage that lost a step that no longer exists still resolves.
    const gone = model(BIG, [
      { id: "x", title: "Only a ghost", nodes: ["no_such_step"] },
      ...suggested,
    ])

    expect(gone.flowStages.map((s) => s.id)).not.toContain("x")
  })
})

describe("the layout, one band per stage", () => {
  it(
    "restart_instance expanded: rows by stage, every node inside its own frame, frames apart, Fit ≥ 0.35",
    async () => {
      const a = await arrange({ spec: BIG, vocabulary, options: { showAll: false, rows: "auto" } })

      expect(a.staged).toBe(true)
      // Each row is part of one stage; a long stage wraps over several rows.
      expect(a.rows).toBeGreaterThanOrEqual(5)
      expect(new Set(a.model.rowStage)).toEqual(new Set(a.model.flowStages.map((s) => s.id)))
      expect(a.metrics.overlaps).toBe(0)
      expect(a.metrics.spineCrossings).toBe(0)
      const frames = stageFrames(a.laid, a.model)

      expect(frames).toHaveLength(a.rows)

      for (const s of a.model.flowStages) {
        const own = frames.filter((f) => f.stageId === s.id)

        expect(own.map((f) => f.part)).toEqual(own.map((_, i) => i))

        for (const f of own) expect(f.parts).toBe(own.length)
      }

      const byStep = stageOfStep(a.model)

      for (const p of a.laid.nodes.values()) {
        const s = stageOfNode({ node: p.node, model: a.model, byStep })

        if (s === null) continue

        expect(
          frames.some((f) => f.stageId === s && inside(p, f)),
          p.node.id,
        ).toBe(true)
      }

      for (let i = 0; i < frames.length; i++)
        for (let j = i + 1; j < frames.length; j++)
          expect(overlap(defined(frames[i], `frame ${i}`), defined(frames[j], `frame ${j}`))).toBe(
            false,
          )

      const b = boundsWith(a.laid, frames)

      expect(fitZoomFor({ width: b.width, height: b.height })).toBeGreaterThanOrEqual(0.35)
    },
    TIMEOUT,
  )

  it(
    "restart_instance with every stage collapsed: five cards, no step drawn, nothing overlaps, Fit ≥ 0.6",
    async () => {
      const stages = model(BIG).flowStages
      const collapsed = new Set(stages.map((s) => s.id))
      const a = await arrange({
        spec: BIG,
        vocabulary,
        options: { showAll: false, rows: "auto", collapsed },
      })
      const cards = [...a.laid.nodes.values()].filter((p) => p.node.kind === "stage")

      expect(cards).toHaveLength(5)
      expect([...a.laid.nodes.values()].filter((p) => p.node.kind === "step")).toHaveLength(0)
      expect(a.metrics.overlaps).toBe(0)
      expect(stageFrames(a.laid, a.model)).toHaveLength(0)
      expect(a.metrics.fitZoom).toBeGreaterThanOrEqual(0.6)
      // The main path still joins the cards, card to card.
      expect(
        a.laid.edges.filter((r) => r.edge.spine && isStageCard(r.edge.source)),
      ).not.toHaveLength(0)
      // The open drawing is kept for placements (never the closed-up one).
      expect(a.expanded).not.toBeNull()
      expect(
        [...defined(a.expanded, "open drawing").nodes.values()].some((p) => p.node.kind === "step"),
      ).toBe(true)
    },
    TIMEOUT,
  )

  it.each(ALL.map((g) => [g.graph_id, g.spec] as const))(
    "%s: each stage collapsed alone draws without overlaps, and every line has both ends",
    async (_, spec) => {
      const stages = model(spec).flowStages

      if (stages.length < 2) {
        expect(collapseModel(model(spec), new Set(stages.map((s) => s.id)))).toEqual(model(spec))

        return
      }

      for (const s of stages) {
        const m = collapseModel(model(spec), new Set([s.id]))
        const ids = new Set(m.nodes.map((n) => n.id))

        for (const e of m.edges) {
          expect(ids.has(e.source), e.id).toBe(true)
          expect(ids.has(e.target), e.id).toBe(true)
        }

        const laid = await layoutModel(m)

        expect(measure({ model: m, laid }).overlaps).toBe(0)
      }
    },
    TIMEOUT,
  )
})

describe("an ending that no stage owns", () => {
  it.each([...ALL, ...demoGraphs()].map((g) => [g.graph_id, g.spec] as const))(
    "%s: is drawn clear of every stage's frame, name bar included",
    async (_, spec) => {
      const { model: m, laid } = await arrange({
        spec,
        vocabulary,
        options: { showAll: false, rows: "auto" },
      })
      const frames = stageFrames(laid, m)
      const byStep = stageOfStep(m)
      const touching = [...laid.nodes.values()].flatMap((p) =>
        stageOfNode({ node: p.node, model: m, byStep }) === null &&
        frames.some(
          (f) => p.x < f.x + f.width && f.x < p.x + p.w && p.y < f.y + f.height && f.y < p.y + p.h,
        )
          ? [p.node.name]
          : [],
      )

      expect(touching).toEqual([])
    },
    TIMEOUT,
  )
})

describe("a collapsed stage (a view)", () => {
  const full = model(BIG)
  const stage = defined(full.flowStages[2], "third stage")
  const m = collapseModel(full, new Set([stage.id]))
  const card = defined(
    m.nodes.find((n) => n.id === stageCardId(stage.id)),
    "stage card",
  )

  it("its steps are hidden and one card stands for them, with its count, summary and ways out", () => {
    for (const id of stage.nodes) expect(m.nodes.some((n) => n.stepId === id)).toBe(false)

    expect(card.kind).toBe("stage")
    expect(card.name).toBe(stage.title)
    const details = defined(card.card, "stage card details")

    expect(details.steps).toEqual(stage.nodes)
    expect(details.summary).toMatch(/\d/)
    expect(details.exits.length).toBeGreaterThan(0)

    for (const x of details.exits) expect(x).toMatch(/^(→|↺ back to) /)

    // Lines inside the stage are gone; lines in and out attach to the card.
    expect(m.edges.some((e) => e.target === card.id)).toBe(true)
    expect(m.edges.some((e) => e.source === card.id)).toBe(true)
    // Every way the open drawing draws is still carried by a line, unless it ran inside the stage.
    const carried = new Set(m.edges.flatMap((e) => e.stepEdges))
    const members = new Set(stage.nodes)

    for (const e of full.edges) {
      const target = defined(
        full.nodes.find((n) => n.id === e.target),
        `drawn node ${e.target}`,
      )
      const internal = members.has(e.source) && members.has(target.stepId)

      for (const id of e.stepEdges) if (!internal) expect(carried.has(id), id).toBe(true)
    }
  })

  it("collapsing changes nothing stored: no positions, the same layout object", () => {
    const layout: JsonObject = { format: "x", nodes: {} }
    const copy: FlowCopy = { spec: BIG, layout }

    collapseModel(full, new Set(full.flowStages.map((s) => s.id)))
    expect(copy.layout).toBe(layout)
    expect(flowPositions(layout).size).toBe(0)
  })

  it("a step in a collapsed stage is found (to open its stage); stages that went are dropped", () => {
    const id = defined(stage.nodes[0], "first step of the stage")

    expect(hiddenIn({ stepId: id, stages: full.flowStages, collapsed: new Set([stage.id]) })).toBe(
      stage.id,
    )
    expect(hiddenIn({ stepId: id, stages: full.flowStages, collapsed: new Set() })).toBeNull()
    expect([...keepCollapsed(new Set([stage.id, "gone"]), full.flowStages)]).toEqual([stage.id])
    expect(
      keepCollapsed(new Set([stage.id]), [defined(full.flowStages[0], "first stage")]).size,
    ).toBe(0)
  })
})

const box = (x: number, y: number) => ({ x, y, width: 40, height: 40 })

describe("frames on a drawing placed by hand", () => {
  it(
    "a frame follows its steps where they are stored; a card sits at the top left of its steps",
    async () => {
      const a = await arrange({
        spec: BIG,
        vocabulary,
        options: { showAll: false, rows: "auto", placed: true },
      })
      const s = defined(a.model.flowStages[1], "second stage")
      const step = defined(s.nodes[0], "first step of the stage")
      const stored = new Map<string, Point>()

      for (const p of a.laid.nodes.values())
        if (p.node.kind === "step" || p.node.kind === "end")
          stored.set(p.node.stepId, { x: p.x, y: p.y })

      const far = {
        x: defined(stored.get(step), `stored position of ${step}`).x + 2000,
        y: defined(stored.get(step), `stored position of ${step}`).y + 1500,
      }

      stored.set(step, far)
      const laid = pinLaid({ laid: a.laid, model: a.model, stored })
      const frame = defined(
        stageFrames(laid, a.model).find((f) => f.stageId === s.id),
        `stage frame ${s.id}`,
      )

      expect(
        inside(
          {
            ...far,
            w: defined(laid.nodes.get(step), `laid-out position of ${step}`).w,
            h: defined(laid.nodes.get(step), `laid-out position of ${step}`).h,
          },
          frame,
        ),
      ).toBe(true)
      expect(frame.x + frame.width).toBeGreaterThan(far.x)
      // Fit frames the frames too.
      const b = boundsWith(laid, stageFrames(laid, a.model))

      expect(b.y).toBeLessThanOrEqual(frame.y)

      // Collapsed while placed by hand: the card goes where the stage's steps are; nothing moves.
      const closed = await arrange({
        spec: BIG,
        vocabulary,
        options: {
          showAll: false,
          rows: "auto",
          placed: true,
          collapsed: new Set([s.id]),
        },
      })

      expect(closed.expanded).toBeNull()
      const shown = pinLaid({ laid: closed.laid, model: closed.model, stored })
      const card = defined(shown.nodes.get(stageCardId(s.id)), "stage card position")
      const top = Math.min(
        ...s.nodes.map((id) => defined(stored.get(id), `stored position of ${id}`).y),
      )

      expect(card.y).toBeGreaterThanOrEqual(top)
      const other = defined(
        defined(a.model.flowStages[0], "first stage").nodes[0],
        "first step of the first stage",
      )

      expect(defined(shown.nodes.get(other), `shown position of ${other}`).x).toBe(
        defined(stored.get(other), `stored position of ${other}`).x,
      )
      expect(defined(shown.nodes.get(other), `shown position of ${other}`).y).toBe(
        defined(stored.get(other), `stored position of ${other}`).y,
      )
    },
    TIMEOUT,
  )

  it("a step dropped inside another stage’s frame moves there; in its own, or outside, it stays", () => {
    const frames: FlowFrame[] = [
      { stageId: "a", part: 0, parts: 1, x: 0, y: 0, width: 400, height: 200 },
      { stageId: "b", part: 0, parts: 1, x: 500, y: 0, width: 400, height: 200 },
      { stageId: "c", part: 0, parts: 1, x: 520, y: 20, width: 100, height: 100 },
    ]

    expect(stageAtDrop({ frames, box: box(700, 120), own: "a" })).toBe("b")
    expect(stageAtDrop({ frames, box: box(100, 50), own: "a" })).toBeNull()
    expect(stageAtDrop({ frames, box: box(1200, 50), own: "a" })).toBeNull()
    // Frames overlap: the smaller one wins, and its own frame keeps it.
    expect(stageAtDrop({ frames, box: box(540, 40), own: "a" })).toBe("c")
    expect(stageAtDrop({ frames, box: box(540, 40), own: "b" })).toBeNull()
  })
})

describe("a placement in a closed-up view is stored in the open drawing", () => {
  it(
    "a shown step keeps its own offset; a new point takes the nearest shown step’s",
    async () => {
      const stages = model(BIG).flowStages
      const a = await arrange({
        spec: BIG,
        vocabulary,
        options: {
          showAll: false,
          rows: "auto",
          collapsed: new Set([defined(stages[1], "second stage").id]),
        },
      })
      const open = defined(a.expanded, "open drawing")
      const shown = a.laid
      const step = defined(
        defined(stages[4], "fifth stage").nodes[0],
        "first step of the fifth stage",
      )
      const o = defined(open.nodes.get(step), `open position of ${step}`)
      const s = defined(shown.nodes.get(step), `shown position of ${step}`)

      expect(openPosition({ open, shown, at: { x: s.x + 10, y: s.y + 20 }, stepId: step })).toEqual(
        {
          x: o.x + 10,
          y: o.y + 20,
        },
      )
      expect(openPosition({ open, shown, at: { x: s.x + 5, y: s.y + 5 } })).toEqual({
        x: o.x + 5,
        y: o.y + 5,
      })
      // Without a closed-up view nothing maps.
      expect(openPosition({ open, shown: open, at: { x: 3, y: 4 }, stepId: step })).toEqual({
        x: 3,
        y: 4,
      })
    },
    TIMEOUT,
  )
})

describe("the stage view", () => {
  it(
    "a tile per expanded stage, one per card, and an Endings tile right of the drawing",
    async () => {
      const stages = model(BIG).flowStages
      const a = await arrange({
        spec: BIG,
        vocabulary,
        options: {
          showAll: false,
          rows: "auto",
          collapsed: new Set([defined(stages[0], "first stage").id]),
        },
      })
      const frames = stageFrames(a.laid, a.model)
      const problems = new Map([
        [defined(defined(stages[1], "second stage").nodes[0], "first step of the second stage"), 2],
      ])
      const tiles = stageTiles({ laid: a.laid, model: a.model, frames, problems })

      // A tile per frame (a wrapped stage has one per row) and one for the card.
      expect(tiles.filter((t) => t.stageId !== null)).toHaveLength(frames.length + 1)
      expect(new Set(tiles.flatMap((t) => (t.stageId ? [t.stageId] : [])))).toEqual(
        new Set(stages.map((s) => s.id)),
      )
      const endings = defined(
        tiles.find((t) => t.stageId === null),
        "tile without a stage",
      )

      expect(endings.title).toBe("Endings")
      expect(endings.x).toBeGreaterThan(
        boundsWith(a.laid, frames).x + boundsWith(a.laid, frames).width,
      )
      expect(
        defined(
          tiles.find((t) => t.stageId === defined(stages[1], "second stage").id),
          "second stage tile",
        ).count,
      ).toMatch(/2 problems inside$/)
    },
    TIMEOUT,
  )
})

const others = (l: JsonObject | null) => canonical({ ...asObject(l), stages: null })

describe("stage edits on the document (layout only)", () => {
  const shown = model(BIG).flowStages
  const layout: JsonObject = {
    format: "f",
    direction: "TB",
    nodes: { a: { x: 1, y: 2, flow: { x: 3, y: 4 } } },
    notes: [{ id: "note_1", text: "Keep me", x: 0, y: 0 }],
    sections: [
      {
        id: "section_1",
        title: "Mine",
        x: 0,
        y: 0,
        width: 10,
        height: 10,
        collapsed: false,
        nodes: [],
      },
    ],
  }
  const copy: FlowCopy = { spec: BIG, layout }

  it("nothing is written until the author changes a stage; then only layout.stages", () => {
    expect(savedStages(layout)).toBeNull()
    expect(writeStages({ copy, shown, next: shown })).toBe(copy)
    expect(
      renameStageIn({
        copy,
        shown,
        stageId: defined(shown[0], "first shown stage").id,
        title: defined(shown[0], "first shown stage").title,
      }),
    ).toBe(copy)
    const renamed = renameStageIn({
      copy,
      shown,
      stageId: defined(shown[0], "first shown stage").id,
      title: "  Who   is it ",
    })

    expect(renamed.spec).toBe(BIG)
    expect(
      defined(defined(savedStages(renamed.layout), "saved stages")[0], "first saved stage").title,
    ).toBe("Who is it")
    expect(defined(savedStages(renamed.layout), "saved stages").slice(1)).toEqual(shown.slice(1))
    // Positions, notes and sections are kept as they were.
    expect(others(renamed.layout)).toBe(others(layout))
  })

  it("move, split, merge; the next load shows them; re-suggest forgets them", () => {
    const step = defined(
      defined(shown[1], "second shown stage").nodes[0],
      "first step of the second shown stage",
    )
    const moved = moveToStageIn({
      copy,
      shown,
      stepIds: [step],
      stageId: defined(shown[0], "first shown stage").id,
    })
    const after = defined(savedStages(moved.layout), "saved stages")

    expect(defined(after[0], "first saved stage").nodes).toContain(step)
    expect(defined(model(BIG, after).flowStages[0], "first stage").nodes).toContain(step)

    const order = (id: string) => defined(shown[2], "third shown stage").nodes.indexOf(id)
    const split = splitStageIn({
      copy,
      shown,
      stageId: defined(shown[2], "third shown stage").id,
      atStep: defined(
        defined(shown[2], "third shown stage").nodes[2],
        "third step of the third shown stage",
      ),
      order,
    })

    expect(savedStages(split.layout)).toHaveLength(shown.length + 1)
    expect(
      defined(defined(savedStages(split.layout), "saved stages")[3], "fourth saved stage").nodes[0],
    ).toBe(defined(shown[2], "third shown stage").nodes[2])

    const merged = mergeWithNextIn({
      copy,
      shown,
      stageId: defined(shown[0], "first shown stage").id,
    })

    expect(savedStages(merged.layout)).toHaveLength(shown.length - 1)
    expect(
      mergeWithNextIn({
        copy,
        shown,
        stageId: defined(shown[shown.length - 1], "last shown stage").id,
      }),
    ).toBe(copy)

    const again = resuggestStages(merged)

    expect(savedStages(again.layout)).toBeNull()
    expect(canonical(again.layout)).toBe(canonical(layout))
    expect(resuggestStages(copy)).toBe(copy)
  })

  it("round trip: stage edits and moves never change the spec or its checksum, on every stored graph", () => {
    for (const g of ALL) {
      const stages = model(g.spec).flowStages
      const start: FlowCopy = { spec: g.spec, layout: null }
      const before = canonical(g.spec)
      let next = renameStageIn({
        copy: start,
        shown: stages,
        stageId: defined(stages[0], "first stage").id,
        title: "Renamed",
      })

      next = moveNodes(
        next,
        new Map([
          [
            defined(defined(stages[0], "first stage").nodes[0], "first step of the first stage"),
            { x: 10, y: 20 },
          ],
        ]),
      )

      if (stages.length > 1)
        next = mergeWithNextIn({
          copy: next,
          shown: defined(savedStages(next.layout), "saved stages"),
          stageId: defined(stages[0], "first stage").id,
        })

      expect(next.spec).toBe(g.spec)
      expect(canonical(next.spec)).toBe(before)
      expect(savedStages(next.layout)).not.toBeNull()
      // A null layout gets the usual header.
      expect(asObject(next.layout).format).toBeDefined()
    }
  })

  it("withStages: null or empty removes the key, and only that key", () => {
    const withS = defined(withStages(layout, shown), "layout with stages")

    expect(withS.stages).toHaveLength(shown.length)
    expect(withStages(withS, null)).toEqual(layout)
    expect(withStages(layout, [])).toBe(layout)
    expect(withStages(null, null)).toBeNull()
  })
})
