/**
 * The last validation's findings on the flow canvas (`features/flow-canvas/model/marks.ts`): a step's problem
 * badge (count, kind, the plain sentences) and the steps the toolbar's count walks through; diff
 * kinds are never problems and problems are never diff marks.
 */
import { describe, expect, it } from "vitest"

import {
  diagnosticsHighlight,
  highlightTally,
  tallyWords,
  type CanvasHighlight,
} from "@/entities/flow/model/highlight"
import { findingSteps, stepDiff, stepFindings } from "@/features/flow-canvas/model/marks"

const diagnostics = [
  { code: "V011", severity: "error" as const, message: "m1", yaml_path: "nodes.ask.prompt" },
  { code: "V030", severity: "warning" as const, message: "m2", yaml_path: "nodes.ask.message" },
  { code: "V020", severity: "warning" as const, message: "m3", yaml_path: "nodes.tell" },
  { code: "V001", severity: "error" as const, message: "m4", yaml_path: "graph.title" },
]

describe("problems on steps", () => {
  const highlight = diagnosticsHighlight(diagnostics, (d) => `said: ${d.message}`)

  it("a step with findings: its count, the worst kind, the plain sentences", () => {
    expect(stepFindings(highlight, "ask")).toEqual({
      kind: "error",
      count: 2,
      messages: ["said: m1", "said: m2"],
    })
    expect(stepFindings(highlight, "tell")).toEqual({
      kind: "warning",
      count: 1,
      messages: ["said: m3"],
    })
    expect(stepFindings(highlight, "done")).toBeNull()
    expect(stepFindings(null, "ask")).toBeNull()
  })

  it("the steps with findings in the canvas order; the toolbar says the verdict’s numbers", () => {
    expect(findingSteps(highlight, ["done", "tell", "ask"])).toEqual(["tell", "ask"])
    expect(tallyWords(highlightTally(highlight))).toBe("2 to fix · 2 suggestions")
  })

  it("diff marks and problems never mix", () => {
    const diff: CanvasHighlight = {
      nodes: new Map([["ask", { kind: "changed", messages: ["moved"] }]]),
    }

    expect(stepFindings(diff, "ask")).toBeNull()
    expect(stepDiff(highlight, "ask")).toBeNull()
    expect(stepDiff(diff, "ask")).toBe("changed")
  })
})
