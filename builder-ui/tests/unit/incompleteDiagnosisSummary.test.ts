import { describe, expect, it } from "vitest"

import { summarizeReport } from "@/features/check-run/model/diagnosis/diagnosis"
import { readReport } from "@/features/check-run/model/report"
import { defined } from "@/shared/lib/defined"

describe("checks without scenario diagnoses", () => {
  it.each(["ERROR", "FAILED"])(
    "explains a %s report instead of saying no problems need attention",
    (status) => {
      const report = defined(
        readReport({
          status,
          error: "Could not load the saved test customer",
          scenarios: [],
        }),
        "report",
      )
      const summary = summarizeReport(report)

      expect(summary.sentence).toContain("could not finish")
      expect(summary.sentence).toContain("Could not load the saved test customer")
      expect(summary.sentence).not.toContain("No problems")
    },
  )
  it("uses the outer run verdict when the report omits its status or is missing entirely", () => {
    expect(summarizeReport(readReport({ scenarios: [] }), "ERROR").sentence).toContain(
      "could not finish",
    )
    expect(summarizeReport(null, "FAILED").sentence).toContain("could not finish")
    expect(summarizeReport(readReport({ status: "PASSED", scenarios: [] })).sentence).toBe(
      "No problems need attention.",
    )
  })
})
