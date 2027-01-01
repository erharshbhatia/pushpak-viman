import { describe, expect, it } from "vitest"

import { coverageEdgeStates, coverageView, edgeRefFromId } from "@/entities/flow/model/coverage"
import { canvasEdgeIds, exitsOf } from "@/entities/flow/model/path"
import type { Coverage } from "@/shared/api/builder/dto"

const coverage: Coverage = {
  total_edges: 18,
  covered_edges: 14,
  total_nodes: 12,
  covered_nodes: 10,
  uncovered_edges: ["ask->end:no"],
  uncovered_nodes: ["end"],
}

describe("coverage model", () => {
  it("shows a count and rounded percent with plain uncovered links", () => {
    expect(coverageView(coverage)).toEqual({
      covered: 14,
      total: 18,
      percent: 78,
      label: "14 of 18 ways covered",
      note: "From the latest test run",
      uncovered: [{ id: "ask->end:no", node: "ask", target: "end", label: "Ask → End: No" }],
    })
    const nested = { ...coverage, uncovered_edges: ["sub/ask->sub/end:timeout"] }

    expect(coverageView(nested).uncovered[0]).toMatchObject({
      node: "sub/ask",
      label: "Ask → End: Timeout",
    })
  })

  it("handles no check and no edges without dividing by zero", () => {
    expect(
      coverageView({ ...coverage, total_edges: 0, covered_edges: 0, uncovered_edges: [] }),
    ).toMatchObject({
      percent: 0,
      label: "0 of 0 ways covered",
      note: expect.stringContaining("until the tests have run"),
      uncovered: [],
    })
  })

  it("says the latest run reached nothing, not that no run happened, when tests ran and covered nothing", () => {
    const none = { ...coverage, covered_edges: 0 }

    expect(coverageView(none, true).note).toContain("The latest run reached none of these ways")
    expect(coverageView(none, false).note).toContain("until the tests have run")
  })

  it("marks all ambiguous parallel exits uncovered without changing exact path matching", () => {
    const exits = exitsOf({
      nodes: {
        ask: {
          type: "BRANCH",
          edges: { next: [{ when: "ctx.a", to: "end" }, { to: "end" }], other: "restarted" },
        },
        end: { type: "COMPLETE" },
        restarted: { type: "COMPLETE" },
      },
    })

    expect([
      ...coverageEdgeStates({ ...coverage, uncovered_edges: ["ask->end:next"] }, exits),
    ]).toEqual([
      ["ask--next--0", "uncovered"],
      ["ask--next--1", "uncovered"],
      ["ask--other--0", "covered"],
    ])
    expect(
      canvasEdgeIds({ id: "ask->end:next", source: "ask", target: "end", label: "next" }, exits),
    ).toEqual([])
  })

  it("maps API identities onto actual canvas exits and never invents missing edges", () => {
    const exits = exitsOf({
      nodes: {
        ask: { type: "CONFIRM", edges: { yes: "restarted", no: "end" } },
        restarted: { type: "COMPLETE" },
        end: { type: "COMPLETE" },
      },
    })

    expect([...coverageEdgeStates(coverage, exits)]).toEqual([
      ["ask--yes--0", "covered"],
      ["ask--no--0", "uncovered"],
    ])
    expect([
      ...coverageEdgeStates(
        { ...coverage, uncovered_edges: ["bad", "unknown->restarted:yes"] },
        exits,
      ).values(),
    ]).toEqual(["covered", "covered"])
    expect(edgeRefFromId("a->b:error:CODE")).toEqual({
      id: "a->b:error:CODE",
      source: "a",
      target: "b",
      label: "error:CODE",
    })
    expect(edgeRefFromId("a->b")).toEqual({ id: "a->b", source: "a", target: "b", label: "" })
    expect(
      coverageView({ ...coverage, uncovered_edges: ["a->b", "bad"] }).uncovered.map((e) => e.label),
    ).toEqual(["A → B", "Bad"])

    for (const id of ["bad", "->b:yes", "a->:yes"]) expect(edgeRefFromId(id)).toBeNull()
  })
})
