/**
 * One rule decides what the canvas dims. A path shown by the path view
 * wins over a part's emphasis and over focus mode. Plus exact generated paths and coverage marks.
 */
import { describe, expect, it } from "vitest"

import { canvasEdgeIds, exitsOf, pathMarks } from "@/entities/flow/model/path"
import { coverageClass, lineCoverage } from "@/features/flow-canvas/model/marks"
import { coveragePath } from "@/features/flow-canvas/model/run-path"
import type { CoveragePath } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"

describe("exact generated paths and coverage marks", () => {
  it("collapses nested graph frame paths onto the root SUBGRAPH card id", () => {
    const exits = exitsOf({
      nodes: {
        identify: { type: "SUBGRAPH", graph: "find_account@1", edges: { next: "done" } },
        done: { type: "COMPLETE" },
      },
    })

    expect(
      coveragePath(
        {
          id: "nested",
          outcome: null,
          nodes: ["find_account/deeper/end"],
          criterion: "EDGES",
          intent: null,

          steps: [],
        },
        exits,
      ).steps,
    ).toEqual([{ nodeId: "identify", via: [] }])
    expect(
      canvasEdgeIds(
        { id: "exit", source: "find_account/end", target: "done", label: "next" },
        exits,
      ),
    ).toEqual(["identify--next--0"])
  })
  const exits = exitsOf({
    nodes: {
      ask: { type: "CONFIRM", edges: { yes: "restarted", no: "end" } },
      restarted: { type: "COMPLETE" },
      end: { type: "COMPLETE" },
    },
  })
  const planned: CoveragePath = {
    id: "p1",
    outcome: null,
    nodes: ["end"],
    criterion: "EDGES",
    intent: null,

    steps: [
      {
        edge: { id: "ask->end:no", source: "ask", target: "end", label: "no" },
        driver: "BUTTON",
        button: "no",
        tool: null,
        source: null,
        duration: null,
        constraints: [],
      },
    ],
  }

  it("uses exact exits, not a success-like approximate walk", () => {
    const result = coveragePath(planned, exits)

    expect(result.approximate).toBe(false)
    expect(result.steps).toEqual([
      { nodeId: "ask", via: [] },
      { nodeId: "end", via: ["ask--no--0"] },
    ])
    expect(pathMarks(result.steps)).toEqual({
      nodes: new Set(["ask", "end"]),
      edges: new Set(["ask--no--0"]),
    })
    expect(coveragePath({ ...planned, steps: [] }, exits).steps).toEqual([
      { nodeId: "end", via: [] },
    ])
    expect(coveragePath({ ...planned, steps: [], nodes: [] }, exits).steps).toEqual([])
  })

  it("matches target and label, handles frame paths, and refuses ambiguous guarded exits", () => {
    const ref = defined(planned.steps[0], "first planned step").edge

    expect(canvasEdgeIds({ ...ref, label: "yes" }, exits)).toEqual([])
    const guarded = exitsOf({
      nodes: {
        ask: {
          type: "BRANCH",
          edges: {
            next: [
              { target: "end", when: "true" },
              { target: "end", when: "false" },
            ],
          },
        },
        end: { type: "COMPLETE" },
      },
    })

    expect(canvasEdgeIds({ ...ref, label: "next" }, guarded)).toEqual([])
    const nested = new Map([
      [
        "sub/ask",
        [{ label: "no", target: "sub/end", edgeId: "sub/ask--no--0", index: 0, words: "No" }],
      ],
    ])

    expect(canvasEdgeIds({ ...ref, source: "sub/ask", target: "sub/end" }, nested)).toEqual([
      "sub/ask--no--0",
    ])
    const root = exitsOf({
      nodes: { sub: { type: "SUBGRAPH", edges: { FOUND: "end" } }, end: { type: "COMPLETE" } },
    })

    expect(
      coveragePath(
        {
          ...planned,
          steps: [
            {
              ...defined(planned.steps[0], "first planned step"),
              edge: { ...ref, source: "sub/ask", target: "sub/end" },
            },
          ],
        },
        root,
      ).steps,
    ).toEqual([{ nodeId: "sub", via: [] }])
  })

  it("gives uncovered exits priority on folded lines and supplies solid/dashed red classes", () => {
    const states = new Map([
      ["a", "covered"],
      ["b", "uncovered"],
    ] as const)

    expect(lineCoverage(states, ["a"])).toBe("covered")
    expect(coverageClass(states, ["a"])).toBe("coverage-covered coverage-solid")
    expect(lineCoverage(states, ["a", "b"])).toBe("uncovered")
    expect(coverageClass(states, ["b"])).toBe("coverage-uncovered coverage-dashed coverage-red")
    expect(lineCoverage(states, [])).toBeNull()
    expect(coverageClass(states, ["unknown"])).toBe("")
  })
})
