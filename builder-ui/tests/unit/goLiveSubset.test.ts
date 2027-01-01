import { describe, expect, it } from "vitest"

import { testsItem } from "@/pages/draft/model/go-live"
import type { CheckRun } from "@/shared/api/builder/dto"

import { checkReport, checkRun, scenarioReport } from "./support/dto-factories"

const run = (ids: string[], status: CheckRun["status"] = "PASSED") =>
  checkRun({
    kind: "GATE",
    status,
    draft_revision: 4,
    scenario_ids: ids,
    report: checkReport({ scenarios: ids.map((id) => scenarioReport({ id, status: "PASSED" })) }),
  })

describe("gate checklist coverage", () => {
  const saved = [{ id: "restarted" }, { id: "refused" }]

  it("requires every saved test, not just a successful subset, before claiming all tests pass", () => {
    const item = testsItem({ saved, run: run(["restarted"]), revision: 4 })

    expect(item).toMatchObject({
      state: "todo",
      action: "run-tests",
    })
    expect(item.text).toContain("full")
  })
  it("accepts a complete report but rejects missing or different test ids, even at the same count", () => {
    expect(testsItem({ saved, run: run(["restarted", "refused"]), revision: 4 }).state).toBe("ok")
    expect(testsItem({ saved, run: run(["restarted", "deleted"]), revision: 4 }).action).toBe(
      "run-tests",
    )
    expect(testsItem({ saved, run: { ...run([]), report: null }, revision: 4 }).action).toBe(
      "run-tests",
    )
    expect(testsItem({ saved: [], run: run([]), revision: 4 }).action).toBe("save-a-test")
    expect(testsItem({ saved, run: run(["restarted"], "ERROR"), revision: 4 }).action).toBe(
      "see-results",
    )
  })
})
