/**
 * The Tests tab's list (pure): each test's latest result, a copy of a test, a test moved up or
 * down, and the tests as a `tests.yaml` (the format "Export" and "Import tests" use).
 */
import { stringify } from "yaml"

import { scenarioIdFor } from "@/features/test-from-chat"
import type { CheckRun } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
import { isObject } from "@/shared/lib/guards"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

export type TestResult = "passed" | "failed" | "error"

/** Each test's result in a run, by test id (a run of some tests has only theirs). */
export function resultsById(run: CheckRun | null): Map<string, TestResult> {
  const out = new Map<string, TestResult>()
  const report: unknown = run?.report
  const scenarios = isObject(report) ? report.scenarios : undefined

  for (const raw of Array.isArray(scenarios) ? scenarios : []) {
    const s = isObject(raw) ? raw : {}

    if (typeof s.id !== "string") continue

    out.set(s.id, resultOf(s.status))
  }

  return out
}

/** A report status as a test result: passed, failed, or (anything else) could not run. */
function resultOf(status: unknown): TestResult {
  if (status === "PASSED") return "passed"

  return status === "FAILED" ? "failed" : "error"
}

/**
 * The entry a link asks to open (`?entry=`): a script entry's index, null for the assert
 * checks, undefined when the link names none.
 */
export function entryParam(entry: string | null): number | null | undefined {
  if (entry === null) return undefined

  return entry === "assert" ? null : Number(entry)
}

interface WithTitleInput {
  s: JsonObject
  title: string
  others: readonly JsonValue[]
}

/**
 * The test renamed to `title`; an id made from the name (or an `S<n>` placeholder) follows it,
 * unique among `others`. An id a developer chose stays.
 */
export function withTitle({ s, title, others }: WithTitleInput): JsonObject {
  const id = typeof s.id === "string" ? s.id : ""
  const old = typeof s.title === "string" ? s.title : ""
  const generated =
    id === "" ||
    /^S\d+$/.test(id) ||
    id === scenarioIdFor(old, others) ||
    id === scenarioIdFor(old, [])

  return generated && title.trim()
    ? { ...s, title, id: scenarioIdFor(title, others) }
    : { ...s, title }
}

/** `tests` with a copy of test `index` right after it, under a new id and "(copy)" in its name. */
export function duplicateAt(tests: readonly JsonValue[], index: number): JsonValue[] {
  const source = asObject(tests[index])
  const title = `${typeof source.title === "string" && source.title.trim() ? source.title.trim() : "Test"} (copy)`
  const copy: Record<string, JsonValue> = {
    ...structuredClone(source),
    id: scenarioIdFor(title, tests),
    title,
  }

  // A copy is the author's own test, not a generated suggestion.
  delete copy.generated

  return [...tests.slice(0, index + 1), copy, ...tests.slice(index + 1)]
}

interface MoveTestInput {
  tests: readonly JsonValue[]
  index: number
  by: -1 | 1
}

/** `tests` with test `index` moved one place (`-1` up, `1` down); unchanged at an end. */
export function moveTest({ tests, index, by }: MoveTestInput): JsonValue[] {
  const to = index + by

  if (to < 0 || to >= tests.length) return [...tests]

  const next = [...tests]

  ;[next[index], next[to]] = [defined(next[to], "next[to]"), defined(next[index], "next[index]")]

  return next
}

/** The tests as `tests.yaml`, as a version's export writes it. */
export function testsYaml(graphId: string, tests: readonly JsonValue[]): string {
  return `# Tests of ${graphId} (your changes, not yet live).\n${stringify({ scenarios: tests })}`
}

/** Which tests the list shows: all, or those with one result. */
export type TestFilter = "all" | "failed" | "passed" | "not-run"

interface FilterTestsInput {
  tests: readonly { id: string; text: string }[]
  results: ReadonlyMap<string, TestResult>
  query: string
  filter: TestFilter
}

/** The indexes of the tests a search and a filter keep, in order. */
export function filterTests({ tests, results, query, filter }: FilterTestsInput): number[] {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean)

  return tests.flatMap((test, index) => {
    const result = results.get(test.id) ?? null
    const kept =
      filter === "all" ||
      (filter === "passed" && result === "passed") ||
      (filter === "failed" && (result === "failed" || result === "error")) ||
      (filter === "not-run" && result === null)
    const text = test.text.toLowerCase()

    return kept && words.every((word) => text.includes(word)) ? [index] : []
  })
}

/** How many tests passed, failed (or could not run) and did not run. */
export function resultCounts(
  ids: readonly string[],
  results: ReadonlyMap<string, TestResult>,
): { passed: number; failed: number; notRun: number } {
  let passed = 0
  let failed = 0

  for (const id of ids) {
    const result = results.get(id)

    if (result === "passed") passed++
    else if (result) failed++
  }

  return { passed, failed, notRun: ids.length - passed - failed }
}
