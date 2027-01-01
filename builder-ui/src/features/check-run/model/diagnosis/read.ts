import type {
  Diagnosis,
  DiagnosisBlame,
  DiagnosisOutcome,
  DiagnosisRoute,
  DiagnosisSummary,
  Fix,
  FixAction,
} from "@/shared/api/builder/diagnosis"
import { defined } from "@/shared/lib/defined"
import { isObject, isOneOf } from "@/shared/lib/guards"
import { parseJson, type JsonValue } from "@/shared/lib/json"

import { BLAME_LABELS, FIX_LABELS, categoryLabel, fixLabel, isKeyOf } from "./words"
import type { CATEGORY_LABELS } from "./words"

/** `value` if it is a plain object, else `{}` (a missing section reads as empty). */
export const record = (value: unknown): Record<string, unknown> => (isObject(value) ? value : {})
/** `value` if it is text with more than spaces, else null. */
export const text = (value: unknown): string | null =>
  typeof value === "string" && value.trim() ? value : null
/** `value` if it is a whole number from 0 up, else null. */
export const index = (value: unknown): number | null =>
  typeof value === "number" && Number.isSafeInteger(value) && value >= 0 ? value : null
/** The text items of `value` when it is a list, else none. */
export const strings = (value: unknown): string[] =>
  Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : []
const list = (value: unknown): unknown[] => (Array.isArray(value) ? value : [])

/** `value` as plain JSON (what `JSON.stringify` keeps), or null when it has none. */
export function jsonValue(value: unknown): JsonValue {
  try {
    const encoded = JSON.stringify(value)

    if (!encoded) return null

    return parseJson(encoded)
  } catch {
    return null
  }
}

const OUTCOMES = [
  "FAILED",
  "ERROR",
  "UNDRIVABLE",
  "SKIPPED",
  "FINDING",
] as const satisfies readonly DiagnosisOutcome[]

const DEFAULT_ACTION: Record<DiagnosisBlame, FixAction> = {
  WORKFLOW: "EDIT_WORKFLOW",
  TEST: "EDIT_TEST",
  TEST_DATA: "EDIT_TEST_DATA",
  ENVIRONMENT: "CONFIGURE",
  ENGINE: "REPORT_BUG",
}

/** The next action a blame always offers when the diagnosis names none of its own. */
export function fallbackFix(blame: DiagnosisBlame): Fix {
  const action = DEFAULT_ACTION[blame]

  return {
    action,
    title: fixLabel(action),
    detail: "",
    target: {},
  }
}

/** A diagnosis route read from raw JSON, or null when it is not an object. */
export function readRoute(value: unknown): DiagnosisRoute | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null

  const r = record(value)

  return { planned: strings(r.planned), taken: strings(r.taken), diverged_at: index(r.diverged_at) }
}

/**
 * Invalid sections are omitted or defaulted; a diagnosis always offers at least one next
 * action.
 */
export function readDiagnosis(value: unknown): Diagnosis | null {
  const r = record(value)

  if (!Object.keys(r).length) return null

  if (!text(r.headline) && !text(r.category) && !text(r.outcome)) return null

  const blame: DiagnosisBlame =
    typeof r.blame === "string" && isKeyOf(BLAME_LABELS, r.blame) ? r.blame : "ENGINE"
  const category = text(r.category) ?? "HARNESS_ERROR"
  const evidence = record(r.evidence)
  const step = record(r.step)
  const location = record(step.location)
  const fixes: Fix[] = list(r.fixes).flatMap((raw) => {
    const f = record(raw)

    if (typeof f.action !== "string" || !isKeyOf(FIX_LABELS, f.action)) return []

    const target = record(f.target)
    const clean: Fix["target"] = {}

    for (const key of ["node", "edge", "check", "fixture", "setting"] as const) {
      const v = text(target[key])

      if (v) clean[key] = v
    }

    const entry = index(target.entry_index)

    if (entry !== null) clean.entry_index = entry

    if (typeof target.remove_check === "boolean") clean.remove_check = target.remove_check

    if (
      target.suggested_value !== undefined &&
      (target.suggested_value !== null || f.action === "UPDATE_EXPECTATION")
    )
      clean.suggested_value = jsonValue(target.suggested_value)

    return [
      {
        action: f.action,
        title: text(f.title) ?? fixLabel(f.action),
        detail: text(f.detail) ?? "",
        target: clean,
      },
    ]
  })
  const outcome = isOneOf(OUTCOMES, r.outcome) ? r.outcome : "ERROR"

  return {
    outcome,
    category,
    blame,
    headline: text(r.headline) ?? categoryLabel(category),
    why: text(r.why) ?? "Review the evidence below to find what needs to change.",
    step: Object.keys(step).length
      ? {
          index: index(step.index),
          entry_kind: text(step.entry_kind),
          node: text(step.node),
          node_label: text(step.node_label),
          expected_edge: text(step.expected_edge),
          taken_edge: text(step.taken_edge),
          location: text(location.file)
            ? {
                file: defined(text(location.file), "text(location.file)"),
                line: index(location.line),
              }
            : null,
        }
      : null,
    route: readRoute(r.route),
    evidence: {
      checks: list(evidence.checks).flatMap((raw) => {
        const c = record(raw)

        return text(c.check)
          ? [
              {
                check: defined(text(c.check), "text(c.check)"),
                expected: jsonValue(c.expected),
                actual: jsonValue(c.actual),
              },
            ]
          : []
      }),
      transcript_tail: strings(evidence.transcript_tail),
      tool: text(evidence.tool),
      tool_error: text(evidence.tool_error),
      detail: text(evidence.detail),
    },
    fixes: fixes.length ? [defined(fixes[0], "fixes[0]"), ...fixes.slice(1)] : [fallbackFix(blame)],
  }
}

/** The engine's diagnosis counts, or null when a count is missing or not a whole number. */
export function readDiagnosisSummary(value: unknown): DiagnosisSummary | null {
  const r = record(value)
  const total = index(r.total)

  if (
    total === null ||
    !r.by_blame ||
    !r.by_category ||
    Array.isArray(r.by_blame) ||
    Array.isArray(r.by_category) ||
    typeof r.by_blame !== "object" ||
    typeof r.by_category !== "object"
  )
    return null

  const counts = (v: unknown) => Object.entries(record(v))
  // Every count was checked above, so this keeps each entry as it is.
  const numbers = (v: unknown) =>
    Object.fromEntries(
      counts(v).flatMap(([key, n]) => {
        const count = index(n)

        return count === null ? [] : [[key, count] as const]
      }),
    )

  if ([...counts(r.by_blame), ...counts(r.by_category)].some(([, n]) => index(n) === null))
    return null

  return {
    total,
    by_blame: numbers(r.by_blame),
    by_category: numbers(r.by_category),
  }
}

/** A diagnosis category the builder has words for. */
export type KnownCategory = keyof typeof CATEGORY_LABELS
