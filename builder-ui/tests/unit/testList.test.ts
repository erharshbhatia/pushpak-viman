/** The Tests tab's list: each test's latest result, duplicate, move, and the tests as tests.yaml. */
import { describe, expect, it } from "vitest"
import { parse } from "yaml"

import {
  duplicateAt,
  filterTests,
  moveTest,
  resultCounts,
  resultsById,
  testsYaml,
} from "@/pages/draft/model/tests/test-list"
import { parseTests } from "@/pages/draft/model/tests/tests-import"
import type { JsonValue } from "@/shared/lib/json"

import { checkReport, checkRun, scenarioReport, type ScenarioReport } from "./support/dto-factories"
import { objectAt } from "./support/json"

const tests: JsonValue[] = [
  { id: "a", title: "A", script: [{ user: "hi" }] },
  { id: "b", title: "B", generated: { path_id: "p" }, script: [] },
]

/**
 * A result as an older engine may send it, with no test id. The type says every result has an
 * id; the reader must still skip one that has none, so the id is removed at runtime.
 */
function withoutId(result: ScenarioReport): ScenarioReport {
  const older: Partial<ScenarioReport> = result

  delete older.id

  return result
}

describe("the list of tests", () => {
  it("reads each test result from a run, whole or of some tests", () => {
    const run = checkRun({
      report: checkReport({
        scenarios: [
          scenarioReport({ id: "a", status: "PASSED" }),
          scenarioReport({ id: "b", status: "FAILED" }),
          scenarioReport({ id: "c", status: "ERROR" }),
          withoutId(scenarioReport({ id: "d", status: "PASSED" })),
        ],
      }),
    })

    expect([...resultsById(run)]).toEqual([
      ["a", "passed"],
      ["b", "failed"],
      ["c", "error"],
    ])
    expect(resultsById(null).size).toBe(0)
    expect(resultsById(checkRun({ report: null })).size).toBe(0)
  })

  it("duplicates a test after itself, as the author’s own copy", () => {
    const next = duplicateAt(tests, 1)

    expect(next.map((t) => objectAt(t).id)).toEqual(["a", "b", "b_copy"])
    expect(next[2]).toMatchObject({ title: "B (copy)", script: [] })
    expect(next[2]).not.toHaveProperty("generated")
    expect(tests[1]).toHaveProperty("generated")
  })

  it("moves a test up or down, and not past an end", () => {
    expect(moveTest({ tests, index: 0, by: 1 }).map((t) => objectAt(t).id)).toEqual(["b", "a"])
    expect(moveTest({ tests, index: 0, by: -1 })).toEqual(tests)
    expect(moveTest({ tests, index: 1, by: 1 })).toEqual(tests)
  })

  it("exports tests.yaml that imports back unchanged", () => {
    const text = testsYaml("pay", tests)

    expect(text.startsWith("# Tests of pay")).toBe(true)
    expect(parse(text)).toEqual({ scenarios: tests })
    expect(parseTests(text)).toEqual({ ok: true, scenarios: tests })
  })
})

describe("browsing the list", () => {
  const rows = [
    { id: "a", text: "Restarts by menu · taps Yes" },
    { id: "b", text: "Restart abandoned · taps Retry" },
    { id: "c", text: "Cooldown after three failures" },
  ]
  const results = new Map([
    ["a", "passed" as const],
    ["b", "error" as const],
  ])

  it("filters by the last results", () => {
    expect(filterTests({ tests: rows, results, query: "", filter: "all" })).toEqual([0, 1, 2])
    expect(filterTests({ tests: rows, results, query: "", filter: "passed" })).toEqual([0])
    expect(filterTests({ tests: rows, results, query: "", filter: "failed" })).toEqual([1])
    expect(filterTests({ tests: rows, results, query: "", filter: "not-run" })).toEqual([2])
  })

  it("finds tests by every word typed, in any case", () => {
    expect(filterTests({ tests: rows, results, query: "restart", filter: "all" })).toEqual([0, 1])
    expect(filterTests({ tests: rows, results, query: "TAPS retry", filter: "all" })).toEqual([1])
    expect(filterTests({ tests: rows, results, query: "  ", filter: "failed" })).toEqual([1])
    expect(
      filterTests({ tests: rows, results, query: "nothing like this", filter: "all" }),
    ).toEqual([])
  })

  it("counts passed, failed and not run", () => {
    expect(resultCounts(["a", "b", "c"], results)).toEqual({ passed: 1, failed: 1, notRun: 1 })
    expect(resultCounts([], results)).toEqual({ passed: 0, failed: 0, notRun: 0 })
  })
})
