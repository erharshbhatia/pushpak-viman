import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { MemoryRouter } from "react-router-dom"
import { describe, expect, it } from "vitest"

import { deriveDiagnosis } from "@/features/check-run/model/diagnosis/derive"
import { applyExpectation } from "@/features/check-run/model/diagnosis/expectation"
import { diagnosisCanvasLink } from "@/features/check-run/model/diagnosis/links"
import { CheckRunView } from "@/features/check-run/ui/CheckReport"
import type { CoveragePath } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"

import { checkReport, checkRun, scenarioReport } from "./support/dto-factories"

const spec = {
  nodes: {
    lookup: {
      type: "FETCH",
      title: "Find stopped instances",
      calls: { instances: { tool: "compute.list_instances" } },
      edges: { next: "end" },
    },
    end: { type: "END", title: "Finished", edges: {} },
  },
}
const mismatch = (actual = "none", expected = "not_a_real_card") => ({
  status: "FAILED" as const,
  failures: [`script[0]: cursor: expected ${expected}, got ${actual}`],
  transcript: [{ entry: 0, kind: "expect", text: "Check the current card", nodes: [], edges: [] }],
})

describe("diagnosis review regressions", () => {
  it("explains a nonexistent expected card without linking it or offering an absent actual value", () => {
    const d = defined(deriveDiagnosis(mismatch(), { spec }), "diagnosis")

    expect(d.blame).toBe("TEST")
    expect(d.headline).toBe(
      "Expected the conversation at ‘Not a real card’; it was not at any card.",
    )
    expect(d.why).toContain("not a card in this workflow")
    expect(d.fixes.map((f) => f.action)).toEqual(["EDIT_TEST"])
    expect(diagnosisCanvasLink({ graphId: "g", spec, diagnosis: d })).toBeNull()
    expect(
      diagnosisCanvasLink({
        graphId: "g",
        spec,
        diagnosis: {
          ...d,
          step: {
            index: 0,
            node: "not_a_real_card",
            node_label: null,
            entry_kind: "expect",
            expected_edge: null,
            taken_edge: null,
            location: null,
          },
        },
      }),
    ).toBeNull()
  })
  it("orders workflow and entry-edit fixes without adopting rendered values and rejects none/ended cursors", () => {
    const d = defined(deriveDiagnosis(mismatch("end", "lookup"), { spec }), "diagnosis")

    expect(d.fixes.map((f) => f.action)).toEqual(["EDIT_WORKFLOW", "EDIT_TEST"])
    expect(d.fixes[0].target.node).toBe("lookup")
    expect(defined(d.fixes[1], "second fix").target).toMatchObject({
      entry_index: 0,
      check: "cursor",
    })
    expect(diagnosisCanvasLink({ graphId: "g", spec, diagnosis: d, fix: d.fixes[0] })).toContain(
      "focus=lookup",
    )

    for (const actual of ["none", "ended", "null", "finished"]) {
      expect(
        deriveDiagnosis(mismatch(actual, "lookup"), { spec })?.fixes.map((f) => f.action),
      ).toEqual(["EDIT_WORKFLOW", "EDIT_TEST"])
      expect(
        applyExpectation({
          scenario: { script: [{ expect: { cursor: "lookup" } }] },
          entryIndex: 0,
          check: "cursor",
          suggestedValue: actual,
        }),
      ).toBeNull()
    }
  })
  it("names conflicting conditions by their card, retains tool evidence and locates the blocked edge", () => {
    const d = defined(
      deriveDiagnosis(
        {
          status: "UNDRIVABLE",
          reason: "Contradictory compute.list_instances count/amount constraints",
          generated: { edges: ["lookup->end:next"] },
        },
        { spec, kind: "suggestion" },
      ),
      "diagnosis",
    )

    expect(d.blame).toBe("WORKFLOW")
    expect(d.headline).toContain("Find stopped instances")
    expect(d.headline).not.toContain("compute.list_instances")
    expect(d.evidence.detail).toContain("compute.list_instances")
    expect(d.fixes[0]).toMatchObject({ action: "EDIT_WORKFLOW", target: { node: "lookup" } })
    expect(d.fixes[0].detail).toContain("count and amount")
    expect(d.route?.diverged_at).toBe(0)
  })
  it("provides concrete manual-driver and create-customer instructions", () => {
    const paths: CoveragePath[] = [
      {
        id: "p",
        criterion: "EDGES",
        steps: [
          {
            edge: { id: "lookup->end:next", source: "lookup", target: "end", label: "next" },
            driver: "GUARD",
            constraints: [],
            button: null,
            source: null,
            duration: null,
            tool: null,
          },
        ],
        nodes: ["lookup", "end"],
        intent: null,
        outcome: null,
      },
    ]
    const d = defined(
      deriveDiagnosis(
        {
          kind: "UNDRIVABLE_PATH",
          node: "lookup",
          path_id: "p",
          message:
            "This route cannot be driven: lookup needs more counter events than this route produces.",
        },
        { spec, paths },
      ),
      "diagnosis",
    )

    expect(d).toMatchObject({ category: "NO_DRIVER", blame: "TEST" })
    expect(d.fixes[0].title).toBe("Write this part of the test by hand")
    expect(d.fixes[0].detail).toContain("Find stopped instances")
    expect(d.fixes[0].target.edge).toBe("lookup->end:next")
    const data = defined(
      deriveDiagnosis(
        { status: "UNDRIVABLE", node: "lookup", reason: "No fixture can satisfy amount > 0" },
        { spec },
      ),
      "diagnosis",
    )

    expect(data).toMatchObject({ category: "DATA_UNSATISFIABLE", blame: "TEST_DATA" })
    expect(data.fixes[0].action).toBe("CREATE_TEST_DATA")
    expect(data.fixes[0].detail).toContain("amount > 0")
  })
  it("renders transcript only inside the card, not the old result block", () => {
    const run = checkRun({
      status: "FAILED",
      kind: "GATE",
      report: checkReport({ scenarios: [scenarioReport({ id: "one", ...mismatch() })] }),
    })
    const html = renderToStaticMarkup(
      createElement(
        MemoryRouter,
        {},
        createElement(CheckRunView, {
          run,
          context: {
            scenarios: [],
            nameOf: (id) => id,
            linkOf: () => "/bad",
            diagnosisContext: { spec },
          },
        }),
      ),
    )

    expect(html).not.toContain("plain-failures")
    expect(html).not.toContain("failure-open-step")
    expect(html).not.toContain("test-transcript")
    expect(html).toContain("What happened")
    expect(html).toContain("Check the current card")
  })
})
