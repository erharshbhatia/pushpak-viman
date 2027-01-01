/**
 * Stages: the suggested count, a stage card's summary, saved stages respected and the
 * author's edits (rename, move, split, merge).
 */
import { describe, expect, it } from "vitest"

import {
  idealStageCount,
  mergeWithNext,
  moveToStage,
  renameStage,
  resolveStages,
  splitStage,
  stageSummary,
  suggestStages,
  type Stage,
  type StageGraph,
} from "@/entities/flow/model/stages"
import { defined } from "@/shared/lib/defined"

const stepNode = (type: string) => ({ id: type, type, name: type })

describe("suggested stages", () => {
  it("the count follows the size of the flow", () => {
    expect(idealStageCount(8)).toBe(1)
    expect(idealStageCount(14)).toBe(2)
    expect(idealStageCount(30)).toBe(4)
    expect(idealStageCount(55)).toBe(6)
    expect(idealStageCount(200)).toBe(8)
  })

  it("a stage card says what its steps do", () => {
    expect(
      stageSummary([
        stepNode("ACT"),
        stepNode("WAIT_EVENT"),
        stepNode("CHOOSE"),
        stepNode("CONFIRM"),
        stepNode("FETCH"),
      ]),
    ).toBe("1 action · 1 wait · 2 questions")
    expect(stageSummary([stepNode("SET")])).toBe("1 step")
  })
})

describe("saved stages and the edits", () => {
  const graph: StageGraph = {
    nodes: ["a", "b", "c", "d", "x", "end"].map((id) => ({
      id,
      type: id === "end" ? "COMPLETE" : "SET",
      name: id,
    })),
    edges: [
      { id: "a-b", source: "a", target: "b" },
      { id: "b-c", source: "b", target: "c" },
      { id: "b-x", source: "b", target: "x" },
      { id: "c-d", source: "c", target: "d" },
      { id: "d-end", source: "d", target: "end" },
    ],
    entry: "a",
    spine: ["a", "b", "c", "d", "end"],
    endings: new Set(["end"]),
  }
  const saved: Stage[] = [
    { id: "s1", title: "Start", nodes: ["a", "b", "gone"] },
    { id: "s2", title: "Finish up", nodes: ["c", "d"] },
  ]

  it("are kept on load: a step that went is dropped, a new one joins the stage of the step that dominates it", () => {
    const stages = resolveStages(saved, graph)

    expect(stages).toEqual([
      { id: "s1", title: "Start", nodes: ["a", "b", "x"] },
      { id: "s2", title: "Finish up", nodes: ["c", "d"] },
    ])
    // None saved: the suggestion.
    expect(resolveStages(undefined, graph)).toEqual(suggestStages(graph))
  })

  it("rename, move, split and merge", () => {
    const stages = resolveStages(saved, graph)

    expect(
      defined(renameStage({ stages, id: "s2", title: "  Wrap   up " })[1], "renamed stage s2")
        .title,
    ).toBe("Wrap up")
    expect(
      defined(renameStage({ stages, id: "s2", title: "   " })[1], "renamed stage s2").title,
    ).toBe("Finish up")
    const moved = moveToStage({ stages, nodeId: "c", stageId: "s1" })

    expect(defined(moved[0], "first stage after the move").nodes).toEqual(["a", "b", "x", "c"])
    expect(defined(moved[1], "second stage after the move").nodes).toEqual(["d"])
    // A stage left empty goes.
    expect(moveToStage({ stages: moved, nodeId: "d", stageId: "s1" })).toHaveLength(1)
    const order = new Map(["a", "b", "x", "c", "d"].map((id, i) => [id, i]))
    const split = splitStage({
      stages,
      stageId: "s1",
      atNode: "b",
      order: (id) => defined(order.get(id), `order of ${id}`),
    })

    expect(split.map((s) => [s.title, s.nodes])).toEqual([
      ["Start", ["a"]],
      ["Start (2)", ["b", "x"]],
      ["Finish up", ["c", "d"]],
    ])
    expect(mergeWithNext(split, "s1").map((s) => s.nodes)).toEqual([
      ["a", "b", "x"],
      ["c", "d"],
    ])
    // Merging the last stage, or splitting at its first step, changes nothing.
    expect(mergeWithNext(stages, "s2")).toEqual(stages)
    expect(
      splitStage({
        stages,
        stageId: "s1",
        atNode: "a",
        order: (id) => defined(order.get(id), `order of ${id}`),
      }),
    ).toEqual(stages)
  })
})
