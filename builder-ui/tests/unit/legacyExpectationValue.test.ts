import { describe, expect, it } from "vitest"

import { deriveDiagnosis } from "@/features/check-run/model/diagnosis/diagnosis"
import { defined } from "@/shared/lib/defined"

describe("legacy expectation repair safety", () => {
  it.each([
    "script[1]: says: expected ['Hello'], got replies ['Hi']",
    "script[1]: cursor: expected confirm_pay, got show_summary",
    "script[1]: ctx.approved: expected False, got True",
  ])("does not turn rendered failure text into a replacement value: %s", (failure) => {
    const diagnosis = defined(deriveDiagnosis({ status: "FAILED", failure }), "diagnosis")

    expect(diagnosis.fixes.some((fix) => fix.action === "UPDATE_EXPECTATION")).toBe(false)
    expect(diagnosis.fixes.find((fix) => fix.action === "EDIT_TEST")?.target.entry_index).toBe(1)
  })
})
