/**
 * The draft's side column as ONE panel: the canvas's facts about the open step
 * (`features/flow-canvas/ui/side-column.ts`) composed into the node editor panel. Each way out is described once,
 * "another way out" offers only exits valid for the kind, and an ending is never the start.
 */
import { describe, expect, it } from "vitest"

import { nodesOf } from "@/entities/flow/model/step-exits"
import { vocabularyFrom } from "@/entities/flow/model/vocabulary"
import { buildModel } from "@/features/flow-canvas/model/flow-model"
import type { DrawerEdits } from "@/features/flow-canvas/model/use-flow-edits"
import { canBeStart, sideOf } from "@/features/flow-canvas/ui/side-column"
import { addableLabels } from "@/pages/draft/model/editors/exits/exit-tools"

import { editorCatalogFixture } from "./editorFixtures"
import { catalogFixture, graphFixtures } from "./fixtures"

const editor = editorCatalogFixture()
const vocabulary = vocabularyFrom({
  tools: editor.tools,
  types: editor.types,
  subgraphs: catalogFixture().subgraphs,
  eventSources: editor.eventSources,
})

const edits: DrawerEdits = {
  isStart: () => false,
  makeStart: () => undefined,
  moveToStage: () => undefined,
  stage: null,
}

describe("side column composition", () => {
  const specs = Object.values(graphFixtures()).map((g) => g.spec)

  it("lists each way out once, tagged by label, and never lists a step as reaching itself", () => {
    let steps = 0

    for (const spec of specs) {
      const model = buildModel({
        spec,
        vocabulary,
        options: { showAll: false, rows: "stages", saved: null },
      })

      for (const id of nodesOf(spec).keys()) {
        steps += 1
        const side = sideOf({
          stepId: id,
          spec,
          model,
          vocabulary,
          edits,
          onSelect: () => undefined,
        })
        const labels = (model.exits.get(id) ?? []).map((e) => e.label)

        for (const label of side.tags.keys()) expect(labels).toContain(label)

        expect(side.reachedFrom.every((r) => r.stepId !== id)).toBe(true)
        expect(side.summary.length).toBeGreaterThan(0)
      }
    }

    expect(steps).toBeGreaterThan(10)
  })

  it('offers "make this the start" never on an ending, and only while editing', () => {
    let endings = 0

    for (const spec of specs) {
      const model = buildModel({
        spec,
        vocabulary,
        options: { showAll: false, rows: "stages", saved: null },
      })

      for (const id of nodesOf(spec).keys()) {
        const ending = model.endings.has(id)

        endings += ending ? 1 : 0
        const editing = sideOf({
          stepId: id,
          spec,
          model,
          vocabulary,
          edits,
          onSelect: () => undefined,
        })

        expect(editing.start === null).toBe(ending)
        expect(
          sideOf({ stepId: id, spec, model, vocabulary, edits: null, onSelect: () => undefined })
            .start,
        ).toBeNull()
      }
    }

    expect(endings).toBeGreaterThan(0)
    expect(canBeStart(true)).toBe(false)
    expect(canBeStart(false)).toBe(true)
  })
})

describe('"another way out" offers only exits valid for the kind', () => {
  const common = new Set(["timeout", "error", "skip"])
  const none = new Set<string>()

  it('"If time runs out" only for kinds that can time out', () => {
    expect(addableLabels({ type: "FETCH", common, used: none, main: [] })).toContain("timeout")
    expect(addableLabels({ type: "ACT", common, used: none, main: [] })).toContain("timeout")
    expect(addableLabels({ type: "RESPOND", common, used: none, main: [] })).not.toContain(
      "timeout",
    )
    expect(addableLabels({ type: "BRANCH", common, used: none, main: [] })).not.toContain("timeout")
  })
  it("leaves out the exits already in use or already listed", () => {
    expect(
      addableLabels({ type: "FETCH", common, used: new Set(["timeout"]), main: ["error"] }),
    ).toEqual([])
  })
})
