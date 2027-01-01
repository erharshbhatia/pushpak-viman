/**
 * Endings and new steps on the flow canvas: every Finish step is a card (even one only a folded
 * failure leads to), and a new step's spot never overlaps a drawn card or one just added.
 */
import { describe, expect, it } from "vitest"

import { vocabularyFrom } from "@/entities/flow/model/vocabulary"
import { arrange } from "@/features/flow-canvas/model/arrange"
import { buildModel } from "@/features/flow-canvas/model/flow-model"
import { freeSpotNear, NEW_STEP_SIZE } from "@/features/flow-canvas/model/positions"
import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"

import { editorCatalogFixture } from "./editorFixtures"
import { catalogFixture } from "./fixtures"

const editor = editorCatalogFixture()
const vocabulary = vocabularyFrom({
  tools: editor.tools,
  types: editor.types,
  subgraphs: catalogFixture().subgraphs,
  eventSources: editor.eventSources,
})
const T = (text: string) => ({ mode: "TEMPLATE", text: { en: { default: text } } })

// "closed" is reached only by a failure exit (folded into a badge); "orphan" by nothing.
const SPEC: JsonObject = {
  graph: { id: "ends", version: 1, kind: "ROOT" },
  entry: "ask",
  nodes: {
    ask: {
      type: "CONFIRM",
      title: "Ask",
      prompt: "q",
      edges: { yes: "tell", exhausted: "closed" },
    },
    tell: { type: "RESPOND", title: "Tell", message: "m", edges: { next: "done" } },
    done: { type: "COMPLETE", title: "Done", outcome: "DONE" },
    closed: { type: "COMPLETE", title: "Closed: no reply", outcome: "ABANDONED" },
    orphan: { type: "COMPLETE", title: "Spare ending", outcome: "DONE" },
  },
  responses: { q: T("Go on?"), m: T("Fine.") },
}

const apart = (
  a: { x: number; y: number; w: number; h: number },
  b: { x: number; y: number; w: number; h: number },
) => a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y

describe("every Finish step is a card on the canvas", () => {
  it("draws endings no ordinary line reaches", () => {
    const model = buildModel({ spec: SPEC, vocabulary, options: { showAll: false, rows: 1 } })
    const drawn = new Set(model.nodes.map((n) => n.stepId))

    for (const id of ["done", "closed", "orphan"]) expect(drawn.has(id), id).toBe(true)
  })
})

describe("a new step is placed in free space", () => {
  it("lands on no drawn card, wherever it is asked for", async () => {
    const { laid } = await arrange({
      spec: SPEC,
      vocabulary,
      options: { showAll: false, rows: "auto" },
    })
    const boxes = [...laid.nodes.values()].map((p) => ({ x: p.x, y: p.y, w: p.w, h: p.h }))

    for (const p of laid.nodes.values()) {
      const at = freeSpotNear({ laid, at: { x: p.x, y: p.y } })
      const box = { x: at.x, y: at.y, w: NEW_STEP_SIZE.width, h: NEW_STEP_SIZE.height }

      for (const b of boxes) expect(apart(box, b)).toBe(true)
    }
  })

  it("three quick adds at the same spot (cards not drawn yet) never overlap each other", async () => {
    const { laid } = await arrange({
      spec: SPEC,
      vocabulary,
      options: { showAll: false, rows: "auto" },
    })
    const centre = { x: laid.width / 2, y: laid.height / 2 }
    const pending = new Map<string, { x: number; y: number }>()

    for (const id of ["inform_1", "choose_1", "inform_2"]) {
      pending.set(id, freeSpotNear({ laid, at: centre, size: undefined, pending }))
    }

    const spots = [...pending.values()].map((s) => ({
      x: s.x,
      y: s.y,
      w: NEW_STEP_SIZE.width,
      h: NEW_STEP_SIZE.height,
    }))

    for (let i = 0; i < spots.length; i++)
      for (let j = i + 1; j < spots.length; j++)
        expect(apart(defined(spots[i], `spot ${i}`), defined(spots[j], `spot ${j}`))).toBe(true)

    for (const p of laid.nodes.values())
      for (const s of spots) expect(apart(s, { x: p.x, y: p.y, w: p.w, h: p.h })).toBe(true)
  })
})
